"""CSV 컬럼 연결과 결과 컬럼 변경을 웹 미리보기·전체 실행에서 함께 쓰는 규칙.
원천 이름이 달라도 내부 기본 이름으로 읽고, 결과 이름을 바꿔도 모델이 다시 연결해 읽는다."""

import codecs
from contextlib import contextmanager
from pathlib import Path
import zipfile

ENTITIES = ["가격", "수량", "크기", "장소", "조직", "사람", "시간", "날짜", "상품명"]
# 원천 CSV가 갖춰야 할 내부 필수 이름이다. 실제 CSV 이름이 다르면 column_map으로 연결한다.
RAW_COLUMNS = ["QA번호", "QA여부", "발화자", "상담내순번", "카테고리", "상담번호", "발화문", "인텐트", "감성", *ENTITIES]
# 기본 전처리 결과 이름이다. rename으로 표시 이름을 바꿔도 모델은 다시 연결해 읽는다.
OUTPUT_COLUMNS = ["consult_id", "qa_id", "split", "category", "seq", "intent", "sentiment", "text", "reply",
                  *[f"ent_{name}" for name in ENTITIES], "reply_tmpl", "reply_has_fact", "norm", "intent_clean"]
# 새 컬럼 만들기의 허용 연산: 복사·글자 수·고정값·소문자·앞뒤 공백 제거.
OPERATIONS = {"copy", "length", "constant", "lowercase", "strip"}


def column_name(value):
    """입력: 컬럼 이름 후보.
    처리: 빈 이름·너무 긴 이름·화면에 보이지 않는 제어 문자가 있는지 확인한다.
    출력: 유효한 컬럼 이름. 잘못된 이름은 저장 전에 오류로 알려 준다."""
    if not isinstance(value, str) or not value.strip() or len(value) > 120 or any(ord(c) < 32 for c in value):
        raise ValueError("컬럼 이름은 비어 있지 않은 120자 이내 문자열이어야 합니다.")
    return value


def csv_settings(config=None):
    """입력: csv의 인코딩·구분자·column_map 설정.
    처리: 읽을 수 있는 인코딩, 한 글자 구분자, 중복되지 않은 필수 컬럼 연결인지 확인한다.
    출력: pandas.read_csv 옵션과 내부 필수 이름 → 실제 CSV 이름의 대응표.
    예: 발화문: 문의내용이면 CSV의 문의내용을 발화문으로 연결한다.
    모든 원천 값을 문자열로 읽어 상담번호 001의 앞쪽 0이 사라지지 않게 한다."""
    settings = (config or {}).get("csv", {})
    if not isinstance(settings, dict) or set(settings) - {"encoding", "delimiter", "column_map"}:
        raise ValueError("CSV 설정에는 encoding, delimiter, column_map만 사용할 수 있습니다.")
    encoding, delimiter = settings.get("encoding", "utf-8-sig"), settings.get("delimiter", ",")
    if not isinstance(encoding, str):
        raise ValueError("인코딩 이름을 확인하세요.")
    codecs.lookup(encoding)
    if not isinstance(delimiter, str) or len(delimiter) != 1 or delimiter in "\r\n\0":
        raise ValueError("구분자는 쉼표·탭 등 한 글자여야 합니다.")
    supplied = settings.get("column_map", {})
    if not isinstance(supplied, dict) or set(supplied) - set(RAW_COLUMNS):
        raise ValueError("원천 컬럼 연결에는 지정된 필수 항목만 사용할 수 있습니다.")
    mapping = {name: column_name(supplied.get(name, name)) for name in RAW_COLUMNS}
    if len(set(mapping.values())) != len(mapping):
        raise ValueError("서로 다른 필수 항목에 같은 원천 컬럼을 연결할 수 없습니다.")
    return {"encoding": encoding, "sep": delimiter, "dtype": str}, mapping


@contextmanager
def open_csv(entry):
    """입력: ZIP 안 CSV 또는 일반 CSV를 가리키는 항목 entry.
    처리: ZIP 전체를 풀지 않고 원하는 CSV를 바로 연다. 일반 CSV면 파일을 직접 연다.
    출력: 읽을 수 있는 파일 스트림. with 블록이 끝나면 열어 둔 자원을 닫는다."""
    if entry.get("archive"):
        with zipfile.ZipFile(entry["archive"]) as archive:
            with archive.open(entry["member"]) as stream:
                yield stream
    else:
        with Path(entry["path"]).open("rb") as stream:
            yield stream


def raw_sources(directory):
    """입력: 원천 폴더 directory.
    처리: 바로 아래 ZIP과 CSV를 이름순으로 찾고 ZIP 안 CSV 목록도 읽는다.
    출력: 위치·파일 이름·T/V 구분을 담은 목록. 파일 이름에 validation이 있으면 V, 그 외는 T다.
    실제 발화 내용은 이 단계에서 읽지 않는다."""
    entries = []
    for path in sorted(Path(directory).glob("*")):
        split = "V" if "validation" in path.name.lower() else "T"
        if path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as archive:
                entries.extend({"archive": str(path), "member": member, "split": split}
                               for member in sorted(archive.namelist()) if member.lower().endswith(".csv"))
        elif path.suffix.lower() == ".csv":
            entries.append({"path": str(path), "member": path.name, "split": split})
    return entries


def column_rules(config=None):
    """입력: 결과 컬럼의 rename과 add 설정.
    처리: 원래 컬럼 이름, 새 이름의 중복, 허용된 추가 연산, 원본 컬럼 존재 여부를 확인한다.
    새 컬럼은 최대 30개이며, 앞에서 추가한 컬럼을 다음 컬럼의 원본으로 쓸 수 있다.
    출력: 확인한 이름 변경 사전과 추가 규칙 목록.
    예: 문의_길이를 만들려면 원본 문의 컬럼이 먼저 존재해야 한다."""
    rules = (config or {}).get("output_columns", {})
    if not isinstance(rules, dict) or set(rules) - {"rename", "add"}:
        raise ValueError("결과 컬럼 설정에는 rename, add만 사용할 수 있습니다.")
    rename, additions = rules.get("rename", {}), rules.get("add", [])
    if not isinstance(rename, dict) or not isinstance(additions, list) or len(additions) > 30:
        raise ValueError("이름 변경은 사전, 새 컬럼은 최대 30개 목록이어야 합니다.")
    if set(rename) - set(OUTPUT_COLUMNS):
        raise ValueError("이름을 바꿀 결과 컬럼을 확인하세요.")
    names = [column_name(rename.get(name, name)) for name in OUTPUT_COLUMNS]
    if len(set(names)) != len(names):
        raise ValueError("이름 변경 후 중복되는 컬럼이 있습니다.")
    available = set(names)
    for item in additions:
        if not isinstance(item, dict) or set(item) - {"name", "operation", "source", "value"}:
            raise ValueError("새 컬럼 설정 형식이 잘못되었습니다.")
        name, operation = column_name(item.get("name")), item.get("operation")
        if name in available or name in OUTPUT_COLUMNS:
            raise ValueError(f"중복되거나 학습용으로 예약된 컬럼 이름입니다: {name}")
        if not isinstance(operation, str) or operation not in OPERATIONS:
            raise ValueError("새 컬럼은 복사·글자 수·고정값·소문자·공백 제거로 만들 수 있습니다.")
        if operation == "constant":
            if not isinstance(item.get("value", ""), str) or len(item.get("value", "")) > 1000:
                raise ValueError("고정값은 1,000자 이내 문자열이어야 합니다.")
        elif column_name(item.get("source")) not in available:
            raise ValueError(f"새 컬럼의 원본 컬럼이 없습니다: {item.get('source')}")
        available.add(name)
    return rename, additions


def apply_columns(frame, config=None):
    """입력: 결과 표 frame과 이름 변경·추가 규칙.
    처리: 기존 이름을 바꾼 뒤, 새 컬럼을 위에서 아래 순서로 만든다.
    추가는 복사·글자 수·고정값·소문자·앞뒤 공백 제거 중에서 선택한다.
    출력: 바뀐 표와 저장 타입을 알려 주는 attrs 정보.
    예: text → 문의, 문의_길이 = 문의의 글자 수. 길이는 정수 타입으로 저장한다.
    attrs는 원래 컬럼 타입을 유지하는 메모이며 실제 학습 특징이 자동으로 늘어나는 것은 아니다."""
    rename, additions = column_rules(config)
    missing = set(rename) - set(frame.columns)
    if missing:
        raise ValueError(f"이름을 바꿀 컬럼이 결과에 없습니다: {sorted(missing)}")
    result = frame.rename(columns=rename).copy()
    source_names = {rename.get(name, name): name for name in frame.columns}
    types = {}
    for item in additions:
        name, operation = item["name"], item["operation"]
        if operation == "constant":
            result[name], types[name] = item.get("value", ""), "string"
        elif operation == "copy":
            result[name] = result[item["source"]]
            original = source_names.get(item["source"])
            if original is not None:
                source_names[name] = original
            elif item["source"] in types:
                types[name] = types[item["source"]]
        else:
            text = result[item["source"]].fillna("").astype(str)
            if operation == "length":
                result[name], types[name] = text.str.len().astype("int64"), "int64"
            elif operation == "lowercase":
                result[name], types[name] = text.str.lower(), "string"
            else:
                result[name], types[name] = text.str.strip(), "string"
    # pandas의 attrs는 표에 붙이는 메모다. 저장 데이터셋이 원래 타입과 추가 타입을 읽는다.
    result.attrs["column_sources"] = source_names
    result.attrs["column_types"] = types
    return result


class CanonicalSource:
    """저장된 컬럼 이름을 모델이 아는 이름으로 다시 읽는 어댑터.
    예: 저장 컬럼이 문의여도 모델에는 text로 넘겨 기존 계산을 이어 간다."""

    def __init__(self, source, config=None):
        """입력: 작은 묶음으로 읽을 원천 source와 전처리 설정.
        이름 변경 대응표를 기억하여 이후 읽을 때 사용할 준비를 한다."""
        self.source = source
        self.rename, _ = column_rules(config)

    def iter_batches(self, columns=None):
        """입력: 모델이 필요한 기본 컬럼 이름 목록.
        처리: 실제 저장 이름으로 필요한 컬럼만 읽고, 모델의 기본 이름으로 되돌린다.
        출력: 모델이 사용할 작은 표들이 순서대로 나온다."""
        selected = [self.rename.get(name, name) for name in columns] if columns else None
        reverse = {target: source for source, target in self.rename.items()}
        for frame in self.source.iter_batches(columns=selected):
            yield frame.rename(columns=reverse)

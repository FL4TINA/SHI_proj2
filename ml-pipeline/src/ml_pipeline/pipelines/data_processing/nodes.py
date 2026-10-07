"""01 전처리: 가게와 고객의 대화를 학습에 쓸 표로 바꾸는 단계.

쉽게 보면 '대화 기록 → 문의와 답변 짝짓기 → 문의 종류 정리'이다.
c는 고객(customer), s는 가게(shop), T는 원천 학습 자료, V는 원천 검증 자료다.
인텐트(intent)는 '배송 문의', '환불 요청'처럼 문장이 하려는 말을 나타내는 이름표다.
배치(batch)는 큰 자료를 한 번에 읽지 않고 나누어 처리하는 작은 묶음이다.

전체 실행은 load_shop_csvs → stream_shop_qa → clean_intent_batches 순서다.
prepare_shop_qa와 clean_intents는 웹 미리보기처럼 작은 표를 바로 처리할 때도 쓴다.
함수가 내놓은 결과를 파일에 저장하는 일은 Kedro의 catalog.yml에 연결된 데이터셋이 맡는다.
이 단계는 CPU로 실행하며, 사용하는 정리 규칙은 preprocessing/methods/에서 교체한다."""

from pathlib import Path
import logging
import tempfile

import pandas as pd

from ml_pipeline.preprocessing.loader import load_method
from ml_pipeline.preprocessing.columns import apply_columns, csv_settings, open_csv, raw_sources
# Compatibility import used by model fixtures; rule implementations live in methods/.
from ml_pipeline.preprocessing.methods.mldata import normalize

logger = logging.getLogger(__name__)


SHOP_ENTITIES = ["가격", "수량", "크기", "장소", "조직", "사람", "시간", "날짜", "상품명"]
def load_shop_csvs(raw_shop_dir: str, config=None) -> list[dict]:
    """[노드 01] 원천 CSV가 어디에 있고, 필요한 컬럼이 있는지 확인한다.
    
    입력:
        raw_shop_dir: 원천 ZIP 또는 CSV를 넣은 폴더.
        config: CSV 인코딩·구분자·원천 컬럼 이름을 연결한 설정.
    처리:
        1. ZIP 안의 CSV와 폴더에 바로 넣은 CSV의 목록을 만든다.
        2. 각 CSV의 첫 줄인 '컬럼 이름'만 읽는다.
        3. 발화자·발화문·상담번호 등 필요한 컬럼이 빠졌으면 오류로 알려 준다.
    출력:
        파일 위치, ZIP 안 파일 이름, T/V 구분을 담은 작은 목록(raw_shop_csvs).
        CSV의 모든 대화 내용을 메모리에 올리는 단계가 아니다.
    
    예: '발화문' 대신 '문의내용'이라는 컬럼을 썼다면 config의 연결 설정으로 확인한다.
    전체 파일을 읽고 문의·답변을 만드는 일은 다음 노드에서 한다."""
    source = Path(raw_shop_dir)
    parts = raw_sources(source)
    if not parts:
        raise FileNotFoundError(
            f"원천 ZIP이 없습니다: {source.resolve()}. "
            "라벨링데이터_train.zip과 라벨링데이터_validation.zip 또는 CSV를 넣어 주세요."
        )
    settings, mapping = csv_settings(config)
    for entry in parts:
        with open_csv(entry) as stream:
            part = pd.read_csv(stream, **settings, nrows=0)
        missing = set(mapping.values()) - set(part.columns)
        if missing:
            raise ValueError(f"{entry['member']}: 필수 열 누락 {sorted(missing)}")
    logger.info("원천 CSV %s개 확인 완료", len(parts))
    return parts


def prepare_shop_qa(raw: pd.DataFrame, config=None) -> pd.DataFrame:
    """[작은 표 처리용] 고객 문의와 바로 다음 가게 발화를 한 행으로 연결한다.
    
    입력:
        raw: 원천 발화들을 담은 pandas 표. split 컬럼에 T/V 구분이 있어야 한다.
        config: 문장 정리와 답변 틀 만들기에 사용할 전처리 방법.
    처리:
        1. 순번이 숫자가 아니거나, 발화자·문장·상담 정보가 빠진 행을 제외한다.
        2. T/V, 카테고리, 상담번호, 순번을 기준으로 대화를 정렬한다.
        3. 같은 상담 안에서 고객(c) 바로 다음 발화가 가게(s)인지 확인한다.
        4. 바로 다음이 가게일 때만 답변을 붙인다. 그 외에는 답변을 빈칸으로 둔다.
        5. 선택한 방법으로 답변 틀(reply_tmpl)과 비교용 문장(norm)을 만든다.
    출력:
        고객 문의마다 한 행씩 있는 표. 문의(text), 답변(reply), 종류(intent) 등이 들어간다.
    
    예: c '배송비 얼마예요?' → s '3000원입니다.'는 문의·답변 한 쌍이 된다.
    c → c → s라면 첫 고객 발화에는 답변이 붙지 않고, 두 번째 고객 발화에 붙는다.
    기본 mldata 방식은 답변의 가격·숫자를 자리표시자로 바꾼 틀도 만든다.
    웹 미리보기는 앞 200행만 읽으므로 파일 경계에 있는 답변 연결은 전체 실행과 다를 수 있다."""
    method = load_method(config)
    raw = raw.copy()
    raw["발화자"] = raw["발화자"].str.strip()
    raw["seq"] = pd.to_numeric(raw["상담내순번"], errors="coerce")
    # 1. 상담 순서를 알 수 없는 행이나 필수 정보가 빠진 행은 짝짓기에서 제외한다.
    valid = (
        raw["seq"].notna()
        & raw["발화자"].isin(["c", "s"])
        & raw["발화문"].notna()
        & raw["카테고리"].notna()
        & raw["상담번호"].notna()
    )
    raw = raw.loc[valid].sort_values(
        ["split", "카테고리", "상담번호", "seq"], kind="stable"
    ).reset_index(drop=True)
    # 2. 상담번호가 같아도 T/V나 업종이 다르면 서로 다른 상담으로 취급한다.
    key = raw["split"] + "|" + raw["카테고리"] + "|" + raw["상담번호"]
    # 3. shift(-1)은 같은 상담의 바로 다음 행을 현재 행 옆으로 가져온다.
    following = raw.groupby(key)[["발화자", "발화문", *SHOP_ENTITIES]].shift(-1)
    customers = raw.loc[raw["발화자"] == "c"]
    has_reply = following.loc[customers.index, "발화자"] == "s"
    result = pd.DataFrame({
        "consult_id": key.loc[customers.index],
        "split": customers["split"],
        "category": customers["카테고리"],
        "seq": customers["seq"],
        "intent": customers["인텐트"],
        "sentiment": customers["감성"],
        "text": customers["발화문"].str.strip(),
        "reply": following.loc[customers.index, "발화문"].where(has_reply, "").fillna("").str.strip(),
    })
    for entity in SHOP_ENTITIES:
        result[f"ent_{entity}"] = customers[entity].fillna("").str.strip()
    # 4. 답변 틀은 고객의 엔티티가 아니라, 연결된 가게 답변의 엔티티로 만든다.
    reply_entities = following.loc[customers.index, SHOP_ENTITIES].to_numpy()
    result["reply_tmpl"] = [
        method.templatize(reply, dict(zip(SHOP_ENTITIES, entities)) if paired else {})
        for reply, entities, paired in zip(result["reply"], reply_entities, has_reply)
    ]
    result["reply_has_fact"] = result["reply"] != result["reply_tmpl"]
    result["norm"] = result["text"].map(method.normalize)
    return result.reset_index(drop=True)


def clean_intents(qa: pd.DataFrame, intent_merge: dict, config=None) -> pd.DataFrame:
    """[작은 표 처리용] 문의 종류 이름표를 정리하고 결과 컬럼 규칙을 적용한다.
    
    입력:
        qa: 문의·답변 짝을 만든 표.
        intent_merge: 비슷한 의도 이름을 하나로 바꾸는 대응표.
        config: 전처리 방법과 컬럼 이름 변경·추가 설정.
    처리:
        1. 선택한 전처리 방법의 clean_intents를 실행한다.
        2. 기본 mldata는 의도 없는 행·빈 문의를 제외하고 통합표를 적용한다.
        3. 정리된 의도는 intent_clean에 넣고, 기존 intent도 남긴다.
        4. 웹 편집기 등에서 정한 컬럼 이름 변경과 새 컬럼 추가를 적용한다.
    출력:
        정리된 표. 예를 들어 text를 '문의'로 바꾸고 '문의_길이'를 추가할 수 있다.
    
    minimal 등 다른 방법을 선택하면 의도 이름을 정리하는 규칙도 달라질 수 있다.
    큰 파일의 전체 실행에서는 같은 작업을 clean_intent_batches가 묶음별로 수행한다."""
    return apply_columns(load_method(config).clean_intents(qa, intent_merge), config)


def stream_shop_qa(manifest: list[dict], config: dict):
    # Return the iterator from a regular function so Kedro calls dataset.save
    # once; the dataset owns the complete atomic Parquet write.
    """[노드 02] 전체 원천 대화를 작은 묶음으로 내놓는 작업을 준비한다.
    
    입력: 원천 파일 목록(manifest)과 배치 크기·임시 폴더 등의 config.
    출력: 문의·답변 표를 한 묶음씩 받을 수 있는 반복자(iterator).
    
    반복자는 '다음 묶음 주세요'라고 할 때마다 자료를 내놓는 장치라고 보면 된다.
    실제 읽기·정렬·짝짓기는 아래 _stream_shop_qa가 한다.
    Kedro가 이 반복자를 데이터셋에 넘기면 데이터셋이 차례대로 받아 Parquet에 저장한다.
    일반 함수가 반복자를 반환하도록 하여, 저장은 데이터셋이 한 번의 작업으로 관리한다.
    Viz에는 이 노드가 '문의와답변짝짓기', 코드상 노드 식별자는 prepare_shop_qa로 표시된다."""
    return _stream_shop_qa(manifest, config)


def _stream_shop_qa(manifest: list[dict], config: dict):
    """[노드 02의 실제 처리] 큰 대화를 디스크에서 정렬하고 문의·답변 쌍을 조금씩 만든다.
    
    입력: 원천 파일 목록과 전처리·배치·정렬 메모리 설정.
    처리:
        1. CSV를 기본 10,000행씩 읽고 필수 값이 없는 행을 제외한다.
        2. 읽은 발화를 임시 DuckDB에 모은다. DuckDB는 표를 조회·정렬하는 도구다.
        3. 전체 파일에 걸쳐 같은 상담의 발화를 순번대로 정렬한다.
        4. LEAD로 같은 상담 안의 '바로 다음 발화'를 찾아 고객 문의에 붙인다.
        5. 고객(c) 다음이 가게(s)일 때만 답변을 붙이고, 그 외에는 빈 답변으로 둔다.
        6. 문장 정리·답변 틀 생성 후 결과 표를 한 묶음씩 yield한다.
    출력:
        작은 문의·답변 표들이 차례로 나온다. 최종 저장은 데이터셋이 맡는다.
    
    왜 이렇게 하나? 모든 CSV를 큰 표 하나로 만들면 RAM이 부족해 프로세스가 죽을 수 있다.
    정렬 메모리는 설정으로 제한하고, 임시 데이터와 정렬용 작업 파일은 디스크에 둔다.
    예: 고객 발화가 CSV 끝에 있고 답변이 다음 CSV에 있어도 같은 상담이라면 연결한다.
    다음 발화를 찾은 뒤 고객 행만 남겨야 가게 답변이 사라지지 않는다.
    처리가 끝나거나 오류가 나면 연결을 닫고 임시 작업 폴더를 정리한다."""
    import duckdb
    import pyarrow as pa

    method = load_method(config)
    csv_options, column_mapping = csv_settings(config)
    batch_size = int(config.get("batch_size", 10000))
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    scratch = Path(config.get("scratch_dir", "data/02_intermediate/.tmp"))
    scratch.mkdir(parents=True, exist_ok=True)
    rename = {
        "카테고리": "category", "상담번호": "consult", "발화자": "speaker",
        "발화문": "text", "인텐트": "intent", "감성": "sentiment",
        **{entity: f"ent_{entity}" for entity in SHOP_ENTITIES},
    }
    columns = [*rename, "상담내순번"]
    raw_schema = pa.schema([
        *[(name, pa.string()) for name in ["split", *rename.values()]],
        ("seq", pa.float64()), ("row_order", pa.int64()),
    ])
    # 1. 작업 전용 임시 폴더를 만들고, 블록을 벗어나면 자동으로 지운다.
    with tempfile.TemporaryDirectory(prefix="shop-", dir=scratch) as folder:
        connection = duckdb.connect(
            str(Path(folder) / "turns.duckdb"),
            config={
                "memory_limit": config.get("sort_memory_limit", "256MB"),
                "threads": 1,
                "preserve_insertion_order": False,
                "temp_directory": str(Path(folder) / "spill"),
            },
        )
        try:
            connection.register("incoming", pa.Table.from_batches([], schema=raw_schema))
            connection.execute("CREATE TABLE turns AS SELECT * FROM incoming")
            connection.unregister("incoming")
            total, excluded, row_order = 0, 0, 0
            for entry in manifest:
                file_rows = 0
                with open_csv(entry) as stream:
                    for frame in pd.read_csv(
                        stream, **csv_options,
                        usecols=list(column_mapping.values()), chunksize=batch_size,
                    ):
                        frame = frame.rename(columns={source: target for target, source in column_mapping.items()})
                        # 순번이 같을 때도 원천에서 읽은 순서를 유지하는 보조 번호다.
                        frame["row_order"] = range(row_order, row_order + len(frame))
                        row_order += len(frame)
                        frame["speaker"] = frame["발화자"].str.strip()
                        frame["seq"] = pd.to_numeric(frame["상담내순번"], errors="coerce")
                        valid = (
                            frame["seq"].notna() & frame["speaker"].isin(["c", "s"])
                            & frame["발화문"].notna() & frame["카테고리"].notna()
                            & frame["상담번호"].notna()
                        )
                        excluded += int((~valid).sum())
                        frame = frame.loc[valid].drop(columns=["상담내순번", "발화자"]).rename(columns=rename)
                        frame["split"] = entry["split"]
                        table = pa.Table.from_pandas(frame, schema=raw_schema, preserve_index=False)
                        connection.register("incoming", table)
                        connection.execute("INSERT INTO turns BY NAME SELECT * FROM incoming")
                        connection.unregister("incoming")
                        total += len(frame)
                        file_rows += len(frame)
                logger.info("%s: %s행 디스크 적재", entry["member"], f"{file_rows:,}")
            logger.info("전체 %s행, 형식 이상 %s행 제외; 상담 순서 정렬 시작", f"{total:,}", f"{excluded:,}")
            # 2. 파일·읽기 묶음의 경계를 넘어서, 같은 상담의 다음 발화를 찾는다.
            neighbors = ["speaker", "text", *[f"ent_{entity}" for entity in SHOP_ENTITIES]]
            lead = ", ".join(f'LEAD("{name}") OVER conversation AS "next_{name}"' for name in neighbors)
            # 안쪽에서 다음 발화를 붙인 다음, 바깥에서 고객 행만 남긴다.
            # 고객을 먼저 고르면 가게 행이 없어져 문의·답변을 연결할 수 없다.
            query = f"""
                SELECT * FROM (
                    SELECT *, {lead} FROM turns
                    WINDOW conversation AS (
                        PARTITION BY split, category, consult ORDER BY seq, row_order
                    )
                ) WHERE speaker = 'c'
                ORDER BY split, category, consult, seq, row_order
            """
            reader = connection.execute(query).to_arrow_reader(batch_size)
            # 3. 정렬이 끝난 결과도 작은 묶음으로 읽어 RAM 사용량을 제한한다.
            for arrow_batch in reader:
                frame = arrow_batch.to_pandas()
                paired = frame["next_speaker"].eq("s")
                result = pd.DataFrame({
                    "consult_id": frame["split"] + "|" + frame["category"] + "|" + frame["consult"],
                    "split": frame["split"], "category": frame["category"], "seq": frame["seq"],
                    "intent": frame["intent"], "sentiment": frame["sentiment"],
                    "text": frame["text"].str.strip(),
                    "reply": frame["next_text"].where(paired, "").fillna("").str.strip(),
                })
                for entity in SHOP_ENTITIES:
                    result[f"ent_{entity}"] = frame[f"ent_{entity}"].fillna("").str.strip()
                reply_entities = frame[[f"next_ent_{entity}" for entity in SHOP_ENTITIES]].to_numpy()
                result["reply_tmpl"] = [
                    method.templatize(reply, dict(zip(SHOP_ENTITIES, entities)) if ok else {})
                    for reply, entities, ok in zip(result["reply"], reply_entities, paired)
                ]
                result["reply_has_fact"] = result["reply"] != result["reply_tmpl"]
                result["norm"] = result["text"].map(method.normalize)
                # 다음 묶음을 요청받을 때까지 멈춘다. 저장은 Kedro 데이터셋이 맡는다.
                yield result
        finally:
            connection.close()


def clean_intent_batches(batches, intent_merge: dict, config=None):
    """[노드 03] 문의·답변 묶음마다 의도 정리와 컬럼 변경을 적용한다.
    
    입력:
        batches: 이전 노드가 저장한 문의·답변을 작은 표로 읽는 반복자.
        intent_merge: 의도 이름을 통합할 대응표.
        config: 전처리 방법과 결과 컬럼 규칙.
    처리: 묶음을 하나 받을 때마다 선택한 clean_intents → apply_columns 순서로 실행한다.
    출력: 정리된 표를 차례로 내놓는 반복자. 기본 경로는 shop_qa_clean.parquet이다.
    
    전체 자료를 한꺼번에 펼치지 않아 메모리를 아낀다.
    웹 실행은 같은 결과를 data/web_runs/<실행ID>/ 아래에 별도로 저장한다.
    새 컬럼을 추가하면 전처리 파일에는 남지만, 학습 특징으로 사용하는 연결은 별도다."""
    method = load_method(config)
    # 괄호 안의 for는 반복자다. 지금 전부 계산하지 않고, 저장할 때 한 묶음씩 처리한다.
    return (apply_columns(method.clean_intents(batch, intent_merge), config) for batch in batches)

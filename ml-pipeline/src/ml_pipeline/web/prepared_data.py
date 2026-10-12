"""웹에 올린 완성 QA 자료를 검사한다. 파일을 다시 전처리하거나 정답을 바꾸지 않는다."""
from pathlib import Path

# 한 행은 문의 하나와 연결된 답변 하나다. 추가 컬럼은 그대로 남겨 둔다.
QA_STRINGS = (
    "consult_id", "qa_id", "split", "category", "intent", "intent_clean",
    "text", "reply", "reply_tmpl", "norm",
)
QA_COLUMNS = (*QA_STRINGS, "seq", "reply_has_fact")


def validate_uploaded_qa(path):
    """검수 결과 또는 읽을 수 있는 오류를 반환한다. 깨진 파일은 웹의 HTTP 400으로 안내한다."""
    import duckdb
    import pyarrow as pa
    try:
        return _validate_uploaded_qa(path)
    except (duckdb.Error, pa.ArrowException, OSError) as error:
        raise ValueError("QA Parquet 내용을 읽을 수 없습니다. 파일 손상·전체 저장 여부와 드라이브 여유 공간을 확인하세요.") from error


def _validate_uploaded_qa(path):
    """파일의 이름이 아니라 내용·컬럼·모든 행을 확인하고 작은 검수 결과만 반환한다.
    큰 파일을 통째로 메모리에 올리지 않는다. 이상이 있으면 저장 완료로 등록하지 않는다.
    T는 학습, V는 검증/테스트에 쓸 원래 구분이다. 빠진 구분을 임의로 만들어 주지 않는다.
    """
    import duckdb
    import pyarrow as pa
    import pyarrow.parquet as pq
    from ml_pipeline.preprocessing.validation import validate_prepared

    path = Path(path)
    try:
        with pq.ParquetFile(path) as parquet:
            schema = parquet.schema_arrow
            rows = parquet.metadata.num_rows
    except (pa.ArrowException, OSError) as error:
        raise ValueError("올바른 Parquet 파일이 아닙니다. 확장자만 바꾸지 말고 Parquet로 저장하세요.") from error
    missing = set(QA_COLUMNS) - set(schema.names)
    if missing:
        raise ValueError(f"전처리 QA 필수 컬럼 누락: {', '.join(sorted(missing))}. 작업실의 Parquet 규격 안내를 확인하세요.")
    if len(schema.names) != len(set(schema.names)):
        raise ValueError("Parquet 컬럼 이름이 중복되었습니다.")
    if not rows:
        raise ValueError("전처리 Parquet가 비었습니다.")
    wrong = []
    for name in QA_COLUMNS:
        dtype = schema.field(name).type
        if pa.types.is_dictionary(dtype):
            dtype = dtype.value_type
        if name in QA_STRINGS:
            valid = pa.types.is_string(dtype) or pa.types.is_large_string(dtype)
        elif name == "seq":
            valid = pa.types.is_integer(dtype) or pa.types.is_floating(dtype)
        else:
            valid = pa.types.is_boolean(dtype)
        if not valid:
            wrong.append(name)
    if wrong:
        raise ValueError(f"QA 컬럼 자료형 오류: {', '.join(wrong)}. 문장은 문자열, seq는 숫자, reply_has_fact는 boolean이어야 합니다.")
    # 기본 검수는 ID·빈 문의/답변·중복·상담 누출을 검사하고 파일 SHA-256도 남긴다.
    audit = validate_prepared(path)
    if {item["split"] for item in audit["splits"]} != {"T", "V"}:
        raise ValueError("QA Parquet 하나 안에 split='T' 학습 자료와 split='V' 검증 자료가 모두 필요합니다.")
    if {item["part"] for item in audit["val_test"]} != {"val", "test"}:
        raise ValueError("상담 해시 분할 후 val 또는 test가 비었습니다. V 상담 자료를 늘려 주세요.")
    # 모델이 바로 읽을 보조 값도 빠졌는지 확인한다. 누락을 임의 값으로 채우지 않는다.
    with duckdb.connect(config={"memory_limit": "256MB", "threads": 1}) as connection:
        connection.read_parquet(str(path)).create_view("qa")
        invalid = connection.sql("""SELECT count(*) FROM qa WHERE intent IS NULL
            OR norm IS NULL OR trim(norm)='' OR reply_tmpl IS NULL OR trim(reply_tmpl)=''
            OR seq IS NULL OR NOT isfinite(seq) OR reply_has_fact IS NULL""").fetchone()[0]
    if invalid:
        raise ValueError(f"QA 보조 값 누락/오류: {invalid}행. intent·norm·reply_tmpl·seq·reply_has_fact를 확인하세요.")
    audit["columns"] = schema.names
    return audit

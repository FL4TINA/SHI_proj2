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
    if (config or {}).get("input_format", "raw") == "qa_parquet":
        import pyarrow.parquet as pq
        source = Path(config.get("prepared_path", "data/01_raw/prepared/shop_qa.parquet"))
        if not source.is_file():
            raise FileNotFoundError(f"전처리 Parquet가 없습니다: {source.resolve()}")
        required = {"qa_id", "consult_id", "split", "category", "seq", "intent", "sentiment", "text", "reply", "reply_tmpl", "reply_has_fact", "norm", "intent_clean", *[f"ent_{e}" for e in SHOP_ENTITIES]}
        missing = required - set(pq.read_schema(source).names)
        if missing:
            raise ValueError(f"전처리 Parquet 필수 컬럼 누락: {sorted(missing)}")
        return [{"prepared": True, "path": str(source), "member": source.name}]
    if (config or {}).get("input_format", "raw") != "raw":
        raise ValueError("input_format은 raw 또는 qa_parquet여야 합니다.")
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
    """작은 표의 QA 짝짓기 미리보기. 전체 실행과 같은 QA번호·q/a 규칙을 쓴다.
    기본 Q-Q-A는 질문 두 문장을 합친 한 쌍이다. 설정으로 첫/마지막 문장만 고를 수 있다.
    답 없는 Q는 학습 쌍에서 항상 제외한다.
    앞 200행 미리보기는 잘린 상담을 포함하므로 전체 실행의 개수와는 다를 수 있다.
    """
    import duckdb
    from ml_pipeline.preprocessing.pairing import prepare_turns, create_pairs, finish_pairs
    turns = prepare_turns(raw)
    with duckdb.connect() as connection:
        connection.register("incoming", turns)
        connection.execute("CREATE TABLE turns AS SELECT * FROM incoming")
        audit = create_pairs(connection, config)
        result = finish_pairs(connection.sql("SELECT * FROM pairs ORDER BY split,category,consult_id,seq,row_order").df(), load_method(config))
    result.attrs["pairing_audit"] = audit
    return result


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
    # 이미 완성된 Parquet의 최신 intent_clean은 오래된 통합표로 다시 덮지 않는다.
    if (config or {}).get("input_format", "raw") == "qa_parquet":
        if "intent_clean" not in qa:
            raise ValueError("전처리 Parquet에는 intent_clean이 필요합니다.")
        return apply_columns(qa, config)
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


def stream_shop_qa_with_audit(manifest, config):
    """Kedro 연결용: 표 반복자와 제외 개수 기록을 같이 반환한다.
    표 저장을 끝낸 후 기록을 저장하므로 도중 실패한 표를 완성본으로 기록하지 않는다.
    """
    audit = {}
    return _stream_shop_qa(manifest, config, audit), audit


def _stream_shop_qa(manifest: list[dict], config: dict, output_audit=None):
    """전체 원천을 디스크에 모아 QA번호별 연속 질문/답변을 연결한다.
    배치와 파일을 넘는 상담도 연결하고, 화자·순번 검사와 T 우선 완전 중복 제거를 한다.
    이미 전처리한 Parquet는 재짝짓기·재템플릿화하지 않고 검사 후 그대로 읽는다.
    """
    import duckdb
    import pyarrow as pa
    from ml_pipeline.preprocessing.pairing import RAW_RENAME, prepare_turns, create_pairs, finish_pairs
    method = load_method(config)
    batch_size = int(config.get("batch_size", 10000))
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    if manifest and manifest[0].get("prepared"):
        from ml_pipeline.datasets import ParquetBatchSource
        from ml_pipeline.preprocessing.validation import validate_prepared
        audit = validate_prepared(manifest[0]["path"], config)
        if output_audit is not None:
            output_audit.update(audit)
        for frame in ParquetBatchSource(Path(manifest[0]["path"]), batch_size):
            required = {"qa_id", "consult_id", "split", "category", "text", "reply", "intent_clean", "reply_tmpl", "norm"}
            if required - set(frame):
                raise ValueError(f"전처리 Parquet 필수 컬럼 누락: {sorted(required - set(frame))}")
            if frame[["qa_id", "text", "reply", "intent_clean"]].isna().any().any() or not frame.split.isin(["T", "V"]).all():
                raise ValueError("전처리 Parquet의 필수 값 또는 T/V 구분을 확인하세요.")
            yield frame
        return
    csv_options, mapping = csv_settings(config)
    scratch = Path(config.get("scratch_dir", "data/02_intermediate/.tmp"))
    scratch.mkdir(parents=True, exist_ok=True)
    schema = pa.schema([*[(name, pa.string()) for name in ["split", *RAW_RENAME.values()]],
                        ("seq", pa.float64()), ("row_order", pa.int64())])
    with tempfile.TemporaryDirectory(prefix="shop-", dir=scratch) as folder:
        connection = duckdb.connect(str(Path(folder) / "turns.duckdb"), config={
            "memory_limit": config.get("sort_memory_limit", "256MB"), "threads": 1,
            "preserve_insertion_order": False, "temp_directory": str(Path(folder) / "spill")})
        try:
            connection.register("incoming", pa.Table.from_batches([], schema=schema))
            connection.execute("CREATE TABLE turns AS SELECT * FROM incoming")
            connection.unregister("incoming")
            offset, excluded = 0, 0
            for entry in manifest:
                with open_csv(entry) as stream:
                    for raw in pd.read_csv(stream, **csv_options, usecols=list(mapping.values()), chunksize=batch_size):
                        raw = raw.rename(columns={source: target for target, source in mapping.items()})
                        frame = prepare_turns(raw, entry["split"], offset)
                        offset += len(raw)
                        excluded += frame.attrs["excluded"]
                        table = pa.Table.from_pandas(frame, schema=schema, preserve_index=False)
                        connection.register("incoming", table)
                        connection.execute("INSERT INTO turns BY NAME SELECT * FROM incoming")
                        connection.unregister("incoming")
                logger.info("%s: 원천 적재 완료", entry["member"])
            audit = create_pairs(connection, config)
            audit.update(raw_turns=offset, malformed_turns=excluded)
            if output_audit is not None:
                output_audit.update(audit)
            logger.info("QA 짝짓기 검수: %s", audit)
            reader = connection.execute("SELECT * FROM pairs ORDER BY split,category,consult_id,seq,row_order").to_arrow_reader(batch_size)
            for batch in reader:
                yield finish_pairs(batch.to_pandas(), method)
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
    return (clean_intents(batch, intent_merge, config) for batch in batches)

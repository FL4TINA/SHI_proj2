"""완성 QA Parquet의 전체 행을 검사한다. 고객 문장은 보고서에 복사하지 않는다."""
from pathlib import Path
import hashlib
import tempfile
import duckdb


def validate_prepared(path, config=None):
    """필수 값·ID·완전 중복·T/V를 검사하고 의도 수와 상담 해시 분할 개수를 기록한다.
    이미 완성한 자료에 이상이 있으면 조용히 수정하지 않고 입력 단계에서 알려 준다.
    상담번호는 T/V 안의 번호이므로 같은 숫자만으로 같은 상담이라고 판단하지 않는다.
    """
    path = Path(path)
    with tempfile.TemporaryDirectory(prefix="shi-qa-audit-") as temporary:
        with duckdb.connect(config={"memory_limit": (config or {}).get("sort_memory_limit", "256MB"),
                                   "threads": 1, "temp_directory": temporary}) as connection:
            connection.read_parquet(str(path)).create_view("qa")
            checks = {
                "empty_required": "SELECT count(*) FROM qa WHERE qa_id IS NULL OR consult_id IS NULL OR category IS NULL OR text IS NULL OR reply IS NULL OR intent_clean IS NULL OR trim(qa_id)='' OR trim(consult_id)='' OR trim(category)='' OR trim(text)='' OR trim(reply)='' OR trim(intent_clean)='' OR split IS NULL OR split NOT IN ('T','V')",
                "duplicate_ids": "SELECT count(*) FROM (SELECT qa_id FROM qa GROUP BY qa_id HAVING count(*)>1)",
                "exact_duplicates": "SELECT coalesce(sum(n-1),0) FROM (SELECT count(*) n FROM qa GROUP BY category,text,reply HAVING count(*)>1)",
                "consultation_split_leak": "SELECT count(*) FROM (SELECT consult_id FROM qa GROUP BY consult_id HAVING count(distinct split)>1)",
                "invalid_identity": "SELECT count(*) FROM qa WHERE NOT starts_with(consult_id,split||'|'||category||'|') OR NOT starts_with(qa_id,consult_id||'|')",
            }
            audit = {name: int(connection.sql(query).fetchone()[0]) for name, query in checks.items()}
            if any(audit.values()):
                raise ValueError(f"전처리 Parquet 검수 실패: {audit}")
            audit["rows"] = connection.sql("SELECT count(*) FROM qa").fetchone()[0]
            if audit["rows"] == 0:
                raise ValueError("전처리 Parquet가 비었습니다.")
            audit["splits"] = connection.sql("SELECT split,count(*) AS rows,count(distinct consult_id) consultations FROM qa GROUP BY split ORDER BY split").df().to_dict("records")
            audit["intent_counts"] = list(connection.sql("SELECT count(distinct intent),count(distinct intent_clean) FROM qa").fetchone())
            audit["val_test"] = connection.sql("SELECT CASE WHEN right(md5(consult_id),1) IN ('0','2','4','6','8','a','c','e') THEN 'val' ELSE 'test' END part,count(*) AS rows FROM qa WHERE split='V' GROUP BY part ORDER BY part").df().to_dict("records")
    with path.open("rb") as stream:
        audit["file_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
    audit.update(rule_version="qa-2026-10-08", input_format="qa_parquet", provided_clean_labels_preserved=True)
    return audit

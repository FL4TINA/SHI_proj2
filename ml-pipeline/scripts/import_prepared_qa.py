"""최신 QA Parquet를 검사해 작업실 자료로 등록한다. 원천·기존 학습 모델을 덮어쓰지 않는다."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile


def register(source, project):
    """전체 검수 통과 후 고정 자료함에 복사한다. 다른 기존 파일이 있으면 먼저 알려 준다."""
    from ml_pipeline.preprocessing.validation import validate_prepared
    source, project = Path(source).resolve(), Path(project).resolve()
    audit = validate_prepared(source)
    target = project / "data/01_raw/prepared/shop_qa.parquet"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and source != target.resolve():
        import hashlib
        with target.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != audit["file_sha256"]:
                raise FileExistsError(f"다른 QA 자료가 이미 있습니다. 기존 자료를 보관한 뒤 실행하세요: {target}")
    elif source != target.resolve():
        with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as temporary:
            staging = Path(temporary.name)
        try:
            shutil.copyfile(source, staging)
            staging.replace(target)
        finally:
            staging.unlink(missing_ok=True)
    report = project / "data/08_reporting/prepared_input_audit.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(audit, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(f"QA 등록 완료: {audit['rows']:,}행 → {target}")
    print("웹 작업실에서 '최신 QA Parquet · QA번호 짝짓기'를 선택하고 전체 학습을 실행하세요.")
    return audit


def main():
    """--input에 검사할 Parquet를 지정한다. 프로젝트는 이 스크립트가 든 폴더가 기본이다."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--project", default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args()
    register(args.input, args.project)

if __name__ == "__main__":
    main()

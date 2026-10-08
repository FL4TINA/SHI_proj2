"""첫 설치 준비: 전처리에 필요한 기본 규칙 파일이 없을 때만 만들어 준다.
사용자가 이미 수정한 의도 통합표와 답변 교정표는 그대로 둔다."""

import argparse
from importlib.resources import files
from pathlib import Path


def initialize(data_dir="data"):
    """입력: 자료 폴더 data_dir. 기본값은 프로젝트의 data다.
    처리: 원천 shop 폴더를 준비하고, intent_merge.json과 template_fixes.csv가 없으면 기본본을 만든다.
    출력: 이번에 새로 만든 파일 경로 목록. 기존 파일은 목록에 넣지 않는다.
    예: 새 설치는 기본 규칙 2개를 만들고, 다시 실행하면 기존 규칙을 덮어쓰지 않는다."""
    root = Path(data_dir)
    raw = root / "01_raw"
    (raw / "shop").mkdir(parents=True, exist_ok=True)
    (raw / "prepared").mkdir(parents=True, exist_ok=True)
    # 완성된 임베딩 모델 폴더를 넣는 자료함. 문장 벡터 결과 폴더와는 별도다.
    (root / "06_models/embedding_models").mkdir(parents=True, exist_ok=True)
    created = []
    # intent_merge.json은 기존 의도 → 통합 의도의 대응표다.
    # template_fixes.csv는 군집·추천 번호·원문·수정 컬럼을 가진 수동 교정표다.
    # JSON과 CSV에는 주석을 직접 넣지 않고, 읽는 이 코드에서 파일 규격을 설명한다.
    for name in ("intent_merge.json", "intent_merge_20261008.json", "template_fixes.csv"):
        target = raw / name
        content = files("ml_pipeline.resources").joinpath(name).read_bytes()
        try:
            # x 모드는 파일이 이미 있으면 실패하므로 사용자가 수정한 규칙을 덮어쓰지 않는다.
            with target.open("xb") as stream:
                stream.write(content)
        except FileExistsError:
            continue
        created.append(target)
    return created


def main():
    """명령줄의 --data-dir 값을 읽어 기본 자료 폴더를 준비한다.
    새로 만든 규칙 파일의 위치를 화면에 알려 준다. 실제 원천 대화 데이터는 별도로 넣어야 한다."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default="data")
    args = parser.parse_args()
    for path in initialize(args.data_dir):
        print(f"Created default input: {path}")


if __name__ == "__main__":
    main()

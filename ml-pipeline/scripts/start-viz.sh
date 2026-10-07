#!/usr/bin/env bash
set -euo pipefail

# 이 스크립트 위치로 프로젝트 루트를 찾아, 어느 폴더에서 호출해도 같은 프로젝트를 연다.
project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_root"

# 활성화한 환경의 Kedro를 찾는다. 없으면 필요한 설치를 안내한다.
if command -v kedro >/dev/null 2>&1; then
    kedro_executable="$(command -v kedro)"
else
    echo 'Activate the project Python environment and install: pip install -e ".[viz]"' >&2
    exit 1
fi

# Kedro와 같은 환경의 Python을 사용하여 라이브러리 환경이 달라지는 일을 피한다.
python_executable="$(dirname "$kedro_executable")/python"
export PYTHONPATH="$project_root/src${PYTHONPATH:+:$PYTHONPATH}"
# 영역 상자 기능이 있는 Viz 실행기를 켠다. 추가 host·port 옵션은 사용자가 덮어쓸 수 있다.
exec "$python_executable" -m ml_pipeline.viz --host 0.0.0.0 --port 4141 --autoreload "$@"

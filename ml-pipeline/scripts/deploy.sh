#!/usr/bin/env bash
set -euo pipefail
# 스크립트 위치에서 프로젝트 폴더를 찾는다.
project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_root"
with_training=false
job=ml-pipeline
# 옵션으로 학습 이미지 준비 여부와 CPU 사용 여부를 선택한다.
for arg in "$@"; do
    case "$arg" in
        --with-training) with_training=true ;;
        --cpu) job=ml-pipeline-cpu ;;
        *) echo "Unknown option: $arg" >&2; exit 2 ;;
    esac
done
# Linux에서는 현재 사용자 ID로 파일 소유권을 맞춘다.
if [[ "$(uname -s)" == Linux && "$(id -u)" != 0 ]]; then
    export PIPELINE_UID="${PIPELINE_UID:-$(id -u)}"
    export PIPELINE_GID="${PIPELINE_GID:-$(id -g)}"
fi
mkdir -p data conf/local
if [[ "$(uname -s)" == Linux && "$(id -u)" == 0 ]]; then
    chown "${PIPELINE_UID:-1001}:${PIPELINE_GID:-1001}" data
fi
# Docker가 동작하는지와 Compose 설정이 유효한지 먼저 확인한다.
docker info >/dev/null
docker compose --profile training --profile cpu config --quiet
services=(viz)
if $with_training; then services+=(mlflow "$job"); fi
# 웹 이미지를 빌드하고, 요청했으면 학습 이미지도 함께 빌드한다.
runtime_options=(--ensure)
if [[ "$job" == ml-pipeline-cpu ]]; then runtime_options+=(--cpu); fi
if ! $with_training; then runtime_options+=(--web-only); fi
python3 scripts/build-runtime.py "${runtime_options[@]}"
docker compose build "${services[@]}"
# 학습 이미지는 실제 학습 대신 작은 PyTorch 연산으로 CPU·GPU 사용 가능 여부를 검사한다.
if $with_training; then
    if [[ "$job" == ml-pipeline ]]; then
        docker compose run --rm --no-deps "$job" python -c "import torch; assert torch.cuda.is_available(); x=torch.ones(2,device='cuda'); print(torch.cuda.get_device_name(0),(x+x).cpu().tolist())"
    else
        docker compose run --rm --no-deps "$job" python -c "import torch; assert torch.version.cuda is None; print('CPU torch ready:',torch.__version__)"
    fi
fi
# 조회용 Viz를 백그라운드로 켜고 실제 공개 포트로 접속 주소를 만든다.
docker compose up -d viz
published="$(docker compose port viz 4141)"
port="${published##*:}"
url="http://localhost:$port"
# Docker health checks work even when the host has no Python or curl.
# 컨테이너 내부 healthcheck가 성공할 때까지 기다려 준비 완료 여부를 확인한다.
for attempt in $(seq 1 90); do
    container="$(docker compose ps -q viz)"
    health="$(docker inspect "$container" --format '{{.State.Health.Status}}')"
    if [[ "$health" == healthy ]]; then
        echo "READY: $url"
        exit 0
    fi
    sleep 2
done
docker compose logs --tail 60 viz
echo 'Viz did not become healthy.' >&2
exit 1

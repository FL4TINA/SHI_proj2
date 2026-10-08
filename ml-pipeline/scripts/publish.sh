#!/usr/bin/env bash
set -euo pipefail
project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_root"
# 레지스트리/저장소 이름을 받아 배포 이미지의 이름을 만든다.
prefix="${1:?Usage: publish.sh REGISTRY/REPOSITORY [--gpu] [--cpu] [--push]}"
shift
if [[ ! "$prefix" =~ ^[a-z0-9][a-z0-9./_-]+$ ]]; then echo 'Invalid lowercase image prefix.' >&2; exit 2; fi
export VIZ_IMAGE="$prefix:0.8.1-viz"
export GPU_IMAGE="$prefix:0.8.1-gpu"
export CPU_IMAGE="$prefix:0.8.1-cpu"
# 공개 배포에서도 실험 기록 서버가 있어야 하므로 MLflow 이미지를 함께 만든다.
export MLFLOW_IMAGE="$prefix:0.8.1-mlflow"
services=(viz mlflow)
push=false
# GPU·CPU 이미지를 포함할지, 레지스트리에 올릴지를 옵션으로 결정한다.
for arg in "$@"; do
    case "$arg" in
        --gpu) services+=(ml-pipeline) ;;
        --cpu) services+=(ml-pipeline-cpu) ;;
        --push) push=true ;;
        *) echo "Unknown option: $arg" >&2; exit 2 ;;
    esac
done
# 선택한 이미지를 먼저 빌드한다. --push를 준 경우에만 업로드한다.
python3 scripts/build-runtime.py --ensure --web-only
for service in "${services[@]}"; do
    case "$service" in
        ml-pipeline) python3 scripts/build-runtime.py --ensure ;;
        ml-pipeline-cpu) python3 scripts/build-runtime.py --ensure --cpu ;;
    esac
done
docker compose build "${services[@]}"
if $push; then docker compose push "${services[@]}"; fi
# 다른 사용자가 참조할 이미지 이름을 dist/images.env에 기록한다.
mkdir -p dist
printf 'VIZ_IMAGE=%s\nMLFLOW_IMAGE=%s\n' "$VIZ_IMAGE" "$MLFLOW_IMAGE" > dist/images.env
for service in "${services[@]}"; do
    case "$service" in
        ml-pipeline) printf 'GPU_IMAGE=%s\n' "$GPU_IMAGE" >> dist/images.env ;;
        ml-pipeline-cpu) printf 'CPU_IMAGE=%s\n' "$CPU_IMAGE" >> dist/images.env ;;
    esac
done
echo 'Image references: dist/images.env'

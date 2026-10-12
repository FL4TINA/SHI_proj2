#!/usr/bin/env bash
# Linux에서 웹 작업실·실험 기록·학습 실행기를 한 번에 준비한다.
set -euo pipefail
project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$project_root"
worker=worker-cpu
job=ml-pipeline-cpu
old_worker=worker
if [[ "${1:-}" == --gpu ]]; then worker=worker; job=ml-pipeline; old_worker=worker-cpu
elif [[ $# -gt 0 && "${1:-}" != --cpu ]]; then echo 'Usage: start-workbench.sh [--cpu|--gpu]' >&2; exit 2; fi
if [[ "$(uname -s)" == Linux && "$(id -u)" != 0 ]]; then
 export PIPELINE_UID="${PIPELINE_UID:-$(id -u)}" PIPELINE_GID="${PIPELINE_GID:-$(id -g)}"
fi
mkdir -p data conf/local
if [[ "$(id -u)" == 0 ]]; then chown "${PIPELINE_UID:-1001}:${PIPELINE_GID:-1001}" data conf/local; fi
docker info >/dev/null
runtime_options=(--check-only)
if [[ "$job" == ml-pipeline-cpu ]]; then runtime_options+=(--cpu); fi
python3 scripts/build-runtime.py "${runtime_options[@]}"
docker compose build mlflow viz editor "$job"
docker compose stop "$old_worker"
docker compose up -d --wait --wait-timeout 180 mlflow viz editor "$worker"
published="$(docker compose port editor 4141)"
echo "WORKBENCH READY: http://localhost:${published##*:}/editor/workbench"

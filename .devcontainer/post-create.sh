#!/bin/sh
# dev container를 처음 만들 때(또는 Rebuild 때) 한 번 실행된다 (devcontainer.json의 postCreateCommand).
# 실제 판정 모델용 라이브러리(torch 등 약 1GB)는 ML 전달본이 있을 때만 설치한다. 없으면 MODEL_SOURCE=mock으로 개발한다.
set -e
cd /workspace

if [ -f backend/requirements.txt ]; then
  pip install -r backend/requirements.txt
fi

# ML 전달본의 판정 패키지 wheel (드라이브로 받아 ml-pipeline/ML-model/<전달본>/에 둔다, Git 제외)
# 2026-10-14 전체 데이터 전달본(…/runtime/)을 먼저 찾고, 없으면 2026-10-12 앙상블(…/semcache_contract_delivery/dist/), 예전 전달본(…/wheels/)
wheel=$(ls ml-pipeline/ML-model/*/runtime/semcache_core-*.whl 2>/dev/null | sort | tail -n 1)
if [ -z "$wheel" ]; then
  wheel=$(ls ml-pipeline/ML-model/*/*/dist/semcache_core-*.whl 2>/dev/null | sort | tail -n 1)
fi
if [ -z "$wheel" ]; then
  wheel=$(ls ml-pipeline/ML-model/*/wheels/semcache_core-*.whl 2>/dev/null | sort | tail -n 1)
fi
if [ -n "$wheel" ]; then
  echo "ML 전달본 발견: $wheel → 실제 모델 라이브러리 설치 (약 1GB)"
  pip install -r backend/requirements-ml.txt
  pip install --no-deps "$wheel"
else
  echo "ML 전달본 없음 → 실제 모델 라이브러리 설치를 건너뜀 (MODEL_SOURCE=mock으로 개발, 나중에 backend/README.md \"실제 모델\" 참고)"
fi

if [ -f frontend/package.json ]; then
  cd frontend && npm ci
fi

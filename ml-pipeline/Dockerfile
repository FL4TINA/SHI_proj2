# syntax=docker/dockerfile:1
# 공통 기반: Python과 실행 사용자·작업 폴더를 준비한다.
FROM python:3.13-slim-bookworm AS base

ARG PIPELINE_UID=1001
ARG PIPELINE_GID=1001
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/home/pipeline \
    USER=pipeline \
    LOGNAME=pipeline \
    KEDRO_DISABLE_TELEMETRY=1 \
    MLFLOW_DISABLE_AGENT_HINT=1 \
    TORCHINDUCTOR_CACHE_DIR=/tmp/torchinductor_pipeline \
    HF_HOME=/app/data/06_models/huggingface

# LightGBM 등 CPU 라이브러리에 필요한 시스템 패키지와 실행 사용자를 만든다.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/* \
    && if ! getent group "${PIPELINE_GID}" >/dev/null; then groupadd --gid "${PIPELINE_GID}" pipeline; fi \
    && useradd --uid "${PIPELINE_UID}" --gid "${PIPELINE_GID}" --create-home pipeline

WORKDIR /app
COPY requirements/ ./requirements/

# The web image has no PyTorch, CUDA or notebook dependencies.
# 웹 이미지: CUDA·PyTorch 없이 Viz·편집기·EDA를 실행한다.
FROM base AS viz
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install -r requirements/requirements-web.lock.txt \
    && python -m pip check

COPY pyproject.toml README.md ./
# 프로젝트 코드를 이미지에 넣는다. 개발 Compose는 이 코드를 호스트 폴더로 연결할 수 있다.
COPY src/ src/
COPY scripts/package_core.py scripts/package_core.py
COPY conf/base/ conf/base/
COPY docker/entrypoint.sh /usr/local/bin/shi-entrypoint
RUN python -m pip install --no-deps -e . \
    && mkdir -p conf/local data .viz \
    && chown -R "${PIPELINE_UID}:${PIPELINE_GID}" /app \
    && chmod 755 /usr/local/bin/shi-entrypoint
# 웹과 학습은 준비한 사용자 ID로 실행한다.
USER ${PIPELINE_UID}:${PIPELINE_GID}
EXPOSE 4141
ENTRYPOINT ["shi-entrypoint"]
# 컨테이너 시작 때 기본 실행할 명령. docker compose run 뒤 명령을 주면 바꿀 수 있다.
CMD ["python", "-m", "ml_pipeline.viz", "--host", "0.0.0.0", "--port", "4141"]

# MLflow 서버: 별도 GPU 없이 실험 UI·레지스트리·파일 저장을 제공한다.
FROM viz AS tracking
# 추적 서버가 쓰지 않는 자동 작업 워커는 끈다. 학습은 Kedro 서비스가 맡는다.
ENV MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false MLFLOW_SERVER_JOB_ENABLE_PERIODIC_TASKS=false
EXPOSE 5000
CMD ["mlflow", "server", "--host", "0.0.0.0", "--port", "5000", "--backend-store-uri", "sqlite:////app/data/09_tracking/mlflow.db", "--serve-artifacts", "--artifacts-destination", "/app/data/09_tracking/artifacts", "--allowed-hosts", "localhost:*,127.0.0.1:*,mlflow:*,mlflow"]

# CUDA_REQUIRED=0 and the CPU wheel index build the same target for CPU users.
# 학습 이미지: CUDA 또는 CPU PyTorch와 임베딩 의존성을 설치한다.
FROM base AS training
# GPU/CPU 모두 같은 PyTorch 버전을 쓰고 wheel 다운로드 주소로 종류를 정한다.
ARG TORCH_VERSION=2.11.0
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cu126
ARG CUDA_REQUIRED=1
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install "torch==${TORCH_VERSION}" --index-url "${TORCH_INDEX_URL}" \
    && printf 'torch==%s\n' "${TORCH_VERSION}" > /tmp/torch-constraints.txt \
    && python -m pip install -c /tmp/torch-constraints.txt -r requirements/requirements-training.lock.txt \
    && python -m pip check \
    && CUDA_REQUIRED="${CUDA_REQUIRED}" python -c "import os, torch; assert bool(torch.version.cuda) == bool(int(os.environ['CUDA_REQUIRED'])), 'Unexpected torch wheel type'"

COPY pyproject.toml README.md ./
# 프로젝트 코드를 이미지에 넣는다. 개발 Compose는 이 코드를 호스트 폴더로 연결할 수 있다.
COPY src/ src/
COPY scripts/package_core.py scripts/package_core.py
COPY conf/base/ conf/base/
COPY docker/entrypoint.sh /usr/local/bin/shi-entrypoint
RUN python -m pip install --no-deps -e . \
    && mkdir -p conf/local data .viz \
    && chown -R "${PIPELINE_UID}:${PIPELINE_GID}" /app \
    && chmod 755 /usr/local/bin/shi-entrypoint
# 웹과 학습은 준비한 사용자 ID로 실행한다.
USER ${PIPELINE_UID}:${PIPELINE_GID}
RUN python -c "import getpass, os, pwd; from sentence_transformers import SentenceTransformer; assert pwd.getpwuid(os.getuid()).pw_name == 'pipeline'; assert getpass.getuser() == 'pipeline'"
ENTRYPOINT ["shi-entrypoint"]
# 컨테이너 시작 때 기본 실행할 명령. docker compose run 뒤 명령을 주면 바꿀 수 있다.
CMD ["kedro", "run", "--params", "embedding.device=cuda"]

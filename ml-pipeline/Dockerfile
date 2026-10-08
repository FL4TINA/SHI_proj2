# syntax=docker/dockerfile:1
# 앱 코드만 빌드한다. 무거운 설치는 docker/Dockerfile.runtime에 따로 보관한다.
ARG WEB_RUNTIME_IMAGE=shi-ml-runtime:py313-web-v1
ARG TRAINING_RUNTIME_IMAGE=shi-ml-runtime:py313-cu126-torch211-v1

# 웹 환경 재사용. 코드 설치 때도 외부 패키지를 내려받지 않는다.
FROM ${WEB_RUNTIME_IMAGE} AS viz
USER root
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

WORKDIR /app
# 기존 앱 이미지를 재사용할 때도 실행 사용자 ID를 현재 설정으로 맞춘다.
RUN if getent passwd pipeline >/dev/null; then userdel pipeline; fi \
    && if ! getent group "${PIPELINE_GID}" >/dev/null; then groupadd --gid "${PIPELINE_GID}" shi_pipeline; fi \
    && useradd --uid "${PIPELINE_UID}" --gid "${PIPELINE_GID}" --create-home pipeline
COPY pyproject.toml README.md ./
# 프로젝트 코드를 이미지에 넣는다. 개발 Compose는 이 코드를 호스트 폴더로 연결할 수 있다.
COPY src/ src/
COPY scripts/package_core.py scripts/package_core.py
COPY conf/base/ conf/base/
COPY docker/entrypoint.sh /usr/local/bin/shi-entrypoint
RUN python -m pip install --no-index --no-deps --no-build-isolation -e . \
    && mkdir -p conf/local data .viz \
    && chown -R "${PIPELINE_UID}:${PIPELINE_GID}" /app /home/pipeline \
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

# GPU·CPU는 이미 준비한 환경 이미지 이름으로 선택한다.
FROM ${TRAINING_RUNTIME_IMAGE} AS training
USER root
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

WORKDIR /app
# 기존 앱 이미지를 재사용할 때도 실행 사용자 ID를 현재 설정으로 맞춘다.
RUN if getent passwd pipeline >/dev/null; then userdel pipeline; fi \
    && if ! getent group "${PIPELINE_GID}" >/dev/null; then groupadd --gid "${PIPELINE_GID}" shi_pipeline; fi \
    && useradd --uid "${PIPELINE_UID}" --gid "${PIPELINE_GID}" --create-home pipeline
COPY pyproject.toml README.md ./
# 프로젝트 코드를 이미지에 넣는다. 개발 Compose는 이 코드를 호스트 폴더로 연결할 수 있다.
COPY src/ src/
COPY scripts/package_core.py scripts/package_core.py
COPY conf/base/ conf/base/
COPY docker/entrypoint.sh /usr/local/bin/shi-entrypoint
RUN python -m pip install --no-index --no-deps --no-build-isolation -e . \
    && mkdir -p conf/local data .viz \
    && chown -R "${PIPELINE_UID}:${PIPELINE_GID}" /app /home/pipeline \
    && chmod 755 /usr/local/bin/shi-entrypoint
# 웹과 학습은 준비한 사용자 ID로 실행한다.
USER ${PIPELINE_UID}:${PIPELINE_GID}
RUN python -c "import getpass, os, pwd; from sentence_transformers import SentenceTransformer; assert pwd.getpwuid(os.getuid()).pw_name == 'pipeline'; assert getpass.getuser() == 'pipeline'"
ENTRYPOINT ["shi-entrypoint"]
# 컨테이너 시작 때 기본 실행할 명령. docker compose run 뒤 명령을 주면 바꿀 수 있다.
CMD ["kedro", "run", "--params", "embedding.device=cuda"]

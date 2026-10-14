# 백엔드 배포 이미지 (실제 판정 모델 포함). 빌드 기준 폴더는 저장소 루트다 (docker-compose.yml의 build.context).
# 모델 파일(전달 폴더, 약 2.2GB)은 이미지에 넣지 않고 실행할 때 /models로 연결한다.
# 판정 패키지 wheel은 Git에 없는 ML 전달본에서 가져오므로, 전달본이 없는 PC에서는 빌드가 실패한다 (README 참고).

# dev container와 같은 Python 버전
FROM python:3.13.16-slim

# LightGBM이 쓰는 시스템 라이브러리
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 패키지 목록이 그대로면 이 층을 재사용한다 (torch 등 약 1GB를 다시 받지 않는다)
COPY backend/requirements.txt backend/requirements-ml.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-ml.txt

# ML 전달본의 판정 패키지 (다른 전달본을 쓰면 빌드할 때 --build-arg SEMCACHE_WHEEL=경로)
# 2026-10-14 전체 데이터 모델(1.1.0). 옛 앙상블 모델로 되돌릴 때는 1.0.0 wheel로 빌드한다 (1.1.0은 옛 모델을 읽지 못한다)
ARG SEMCACHE_WHEEL=ml-pipeline/ML-model/semantic_cache_handoff_full_20261014/runtime/semcache_core-1.1.0+full20261014-py3-none-any.whl
COPY ${SEMCACHE_WHEEL} /tmp/wheels/
RUN pip install --no-cache-dir --no-deps /tmp/wheels/*.whl && rm -rf /tmp/wheels

COPY backend/app ./app
COPY backend/data ./data

# root가 아닌 사용자로 실행한다
RUN useradd --create-home --uid 1000 semcache
USER semcache

ENV PYTHONUNBUFFERED=1
EXPOSE 8000
# --timeout-graceful-shutdown: 실시간 연결(SSE)이 열려 있어도 5초 뒤 끊고 꺼진다 (없으면 끝나기를 기다려 꺼지지 않는다)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "5"]

FROM python:3.13-slim

# git, curl 설치 후 Node.js 22(LTS) 설치. libgomp1은 LightGBM(실제 판정 모델)이 필요로 하는 시스템 라이브러리
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates git libgomp1 \
    && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace
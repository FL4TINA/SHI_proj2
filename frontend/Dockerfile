# 화면(프론트엔드) 배포 이미지: ① Node로 빌드 → ② nginx에 결과(dist/)만 담는다.
# 최종 이미지에는 Node·node_modules가 없어서 작다. 빌드: 저장소 루트에서 docker compose build frontend

# ---------- ① 빌드 (dev container와 같은 Node 버전) ----------
FROM node:22.23.3-slim AS build
WORKDIR /app
# package.json이 그대로면 이 층을 재사용해서 npm ci를 다시 하지 않는다
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

# ---------- ② 서빙 ----------
FROM nginx:1.27.5-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
# 켜질 때 SITE_USER·SITE_PASSWORD로 접속 비밀번호를 켜거나 끈다 (nginx 이미지가 /docker-entrypoint.d/를 먼저 실행한다)
COPY --chmod=755 basic-auth.sh /docker-entrypoint.d/40-basic-auth.sh
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80

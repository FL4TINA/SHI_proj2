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
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80

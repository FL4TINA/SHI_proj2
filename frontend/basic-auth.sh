#!/bin/sh
# nginx가 켜질 때 실행된다 (nginx 이미지는 /docker-entrypoint.d/의 스크립트를 시작 전에 실행한다).
# SITE_USER, SITE_PASSWORD가 둘 다 있으면 접속 비밀번호(Basic Auth)를 켜고, 없으면 끈다 (개발·로컬용).
# 값은 .env(docker compose) 또는 Secret semcache-secrets(쿠버네티스)에서 온다. 이미지에는 들어 있지 않다.
set -e
AUTH_CONF=/etc/nginx/auth.conf

if [ -n "$SITE_USER" ] && [ -n "$SITE_PASSWORD" ]; then
  # {PLAIN}: nginx가 읽는 비밀번호 파일 형식 중 하나. 파일은 컨테이너 안에만 있고 nginx만 읽는다
  printf '%s:{PLAIN}%s\n' "$SITE_USER" "$SITE_PASSWORD" > /etc/nginx/htpasswd
  chmod 640 /etc/nginx/htpasswd
  chown root:nginx /etc/nginx/htpasswd
  printf 'auth_basic "semcache";\nauth_basic_user_file /etc/nginx/htpasswd;\n' > "$AUTH_CONF"
  echo "basic-auth: 접속 비밀번호 켬 (사용자 $SITE_USER)"
else
  : > "$AUTH_CONF"
  echo "basic-auth: SITE_USER/SITE_PASSWORD가 없어 비밀번호 없이 연다"
fi

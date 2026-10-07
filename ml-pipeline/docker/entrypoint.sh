#!/bin/sh
# 오류나 빠진 변수가 있으면 멈춰 잘못된 상태로 계속 실행하지 않는다.
set -eu

# 웹 기록 폴더와 없는 기본 입력 규칙을 준비한다. 기존 규칙 파일은 유지한다.
mkdir -p .viz data/09_tracking
python -m ml_pipeline.bootstrap
# 기본 웹 실행 또는 사용자가 준 Kedro 명령으로 프로세스를 교체해 종료 신호를 전달한다.
exec "$@"

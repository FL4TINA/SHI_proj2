@echo off
rem 시맨틱 캐시 프로토타입 실행 (bge-m3는 PyTorch 2.6 이상이 필요해 chat_cache 전용 가상환경으로 실행)
cd /d %~dp0
.venv\Scripts\python.exe -m streamlit run app.py

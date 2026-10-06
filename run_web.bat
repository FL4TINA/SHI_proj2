@echo off
rem 답장도우미 웹 서비스 실행 (chat_cache 전용 가상환경). 준비되면 브라우저에서 http://localhost:8000 이 열린다.
cd /d %~dp0
start "" cmd /c "timeout /t 25 >nul && start http://localhost:8000"
.venv\Scripts\python.exe -m uvicorn server:app --port 8000

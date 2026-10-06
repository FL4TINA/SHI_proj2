@echo off
rem EDA 노트북을 브라우저(Jupyter Notebook)로 연다. chat_cache 전용 가상환경 사용 — VS Code 커널 선택이 꼬여도 이걸로 실행된다.
cd /d %~dp0
.venv\Scripts\python.exe -m notebook EDA.ipynb

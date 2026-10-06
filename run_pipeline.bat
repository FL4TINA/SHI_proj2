@echo off
rem 데이터 전처리부터 판정 모델 학습까지 순서대로 실행한다 (1~5단계). 한 단계라도 실패하면 거기서 멈춘다.
rem 필요: data\raw_shop\ 에 AI-Hub 라벨링데이터 zip 2개, .venv 가상환경 (README 참고)
rem 시간: 임베딩을 처음 계산할 때 GPU로 약 15분, CPU면 몇 시간
chcp 65001 >nul
cd /d %~dp0
set PYTHONIOENCODING=utf-8
for %%s in (prepare label_clean semantic_cache verifier model_compare eda) do (
    echo.
    echo ===== %%s.py =====
    .venv\Scripts\python.exe %%s.py || (echo [실패] %%s.py 에서 멈춤 & pause & exit /b 1)
)
echo.
echo 완료. 웹 실행: run_web.bat
pause

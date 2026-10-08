@echo off
rem Prepare Docker services and open the workbench. No source data is bundled.
title SHI Workbench
echo [1/6] Starting PowerShell...
echo Project: %~dp0
powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0scripts\Deploy-MLOps.ps1" -Workbench -OpenBrowser %*
if errorlevel 1 (
    echo START FAILED. Read the error above.
    pause
    exit /b 1
)

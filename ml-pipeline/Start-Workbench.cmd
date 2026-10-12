@echo off
rem Default: CPU workbench. Optional GPU: Start-Workbench.cmd -Gpu.
title SHI Workbench
echo [1/6] Starting PowerShell...
echo Project: %~dp0
powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0scripts\Deploy-MLOps.ps1" -Workbench -OpenBrowser %*
if errorlevel 1 (
    echo START FAILED. Read the error above.
    pause
    exit /b 1
)

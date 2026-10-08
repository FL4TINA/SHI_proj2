@echo off
rem CPU option for a PC without an NVIDIA GPU.
title SHI Workbench CPU
echo [1/6] Starting PowerShell...
echo Project: %~dp0
powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0scripts\Deploy-MLOps.ps1" -Cpu -Workbench -OpenBrowser %*
if errorlevel 1 (
    echo START FAILED. Read the error above.
    pause
    exit /b 1
)

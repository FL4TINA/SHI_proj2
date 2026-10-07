@echo off
rem CPU option for a PC without an NVIDIA GPU.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Deploy-MLOps.ps1" -Cpu -Workbench -OpenBrowser %*
if errorlevel 1 pause

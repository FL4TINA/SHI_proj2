@echo off
rem Explicit environment update. Normal code updates use Start-Workbench.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Build-Runtime.ps1" -Cpu %*
if errorlevel 1 (pause & exit /b 1)
echo Environment ready. Run Start-Workbench-CPU.cmd to update the app.
pause

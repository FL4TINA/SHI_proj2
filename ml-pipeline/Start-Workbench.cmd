@echo off
rem Prepare Docker services and open the workbench. No source data is bundled.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Deploy-MLOps.ps1" -Workbench -OpenBrowser %*
if errorlevel 1 pause

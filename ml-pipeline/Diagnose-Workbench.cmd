@echo off
rem Read-only diagnostics: no builds, downloads, training or data cleanup.
title SHI Workbench Diagnostics
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Diagnose-Workbench.ps1" %*
pause

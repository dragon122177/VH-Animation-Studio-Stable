@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0VH-Setup.ps1" %*
if errorlevel 1 (
  pause
  exit /b 1
)
exit /b 0

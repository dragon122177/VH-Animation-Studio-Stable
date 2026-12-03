@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
call "%~dp0VCVH-Setup.bat" -Mode Full || exit /b 1
pause

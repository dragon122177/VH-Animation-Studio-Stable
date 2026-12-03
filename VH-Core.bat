@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
call "%~dp0VCVH-Setup.bat" -Mode Core || exit /b 1
call "%~dp0VH.bat"

@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"
set "JSON=%~1"
if not defined JSON set /p "JSON=Path to public cardinfo JSON file: "
set "JSON=%JSON:"=%"
if not exist "%~dp0.venv\Scripts\python.exe" (
 echo Run VCVH-Setup.bat first.
 pause
 exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -s -m vh_engine.installation.cardmap_import "%JSON%"
if errorlevel 1 (
 pause
 exit /b 1
)
pause

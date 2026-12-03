@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
call "%~dp0VCVH-Setup.bat" || exit /b 1
set "PYTHONPATH=%~dp0src"
set "PYTHONNOUSERSITE=1"
set "PYTHONIOENCODING=utf-8"
set "TORCH_FORCE_WEIGHTS_ONLY_LOAD=1"
set "U2NET_HOME=%~dp0models\rembg"
set "PYW=%~dp0.venv\Scripts\pythonw.exe"
if not exist "%PYW%" set "PYW=%~dp0.venv\Scripts\python.exe"
start "" "%PYW%" -m vh_engine.bootstrap.launch

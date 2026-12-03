@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"
set "PYTHONNOUSERSITE=1"
set "TORCH_FORCE_WEIGHTS_ONLY_LOAD=1"
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo Open VH.bat first to prepare the local environment.
  pause
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -m vh_engine.bootstrap.setup Sharpen
if errorlevel 1 (
  echo Real-ESRGAN preparation failed. See the error above.
  pause
  exit /b 1
)
echo Real-ESRGAN is ready. Open VH.bat.
pause

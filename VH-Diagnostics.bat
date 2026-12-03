@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Existing VH environment not found.
  pause
  exit /b 1
)
set "PYTHONPATH=%~dp0src"
".venv\Scripts\python.exe" -s -m vh_engine.installation.diagnostics --root "%CD%" --output "VH-Diagnostic-%RANDOM%-%RANDOM%.json"
pause

@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
set LITELLM_LOCAL_MODEL_COST_MAP=True
if exist ".venv\Scripts\python.exe" set "PATH=%CD%\.venv\Scripts;%PATH%"
if not exist "tau2\src\tau2" (
  echo Run python prepare_tau.py and install requirements first. See README.md.
  exit /b 1
)
if not exist "frontend\dist\index.html" (
  echo Build frontend first. See README.md.
  exit /b 1
)
cd backend
python serve.py

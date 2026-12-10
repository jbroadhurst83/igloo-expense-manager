@echo off
REM One-time setup and run helper for Windows. Usage: run-probe.bat report
setlocal
cd /d "%~dp0"
where py >nul 2>nul || (echo Python 3.10+ is required: https://www.python.org/downloads/windows/ & exit /b 1)
if not exist .venv (
  py -3 -m venv .venv || exit /b 1
  .venv\Scripts\python -m pip install --upgrade pip >nul
  .venv\Scripts\python -m pip install -r requirements.txt || exit /b 1
)
.venv\Scripts\python -m igloo_perk %*

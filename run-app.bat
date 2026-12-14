@echo off
REM Igloo Expense Manager - developer preview launcher (Phase 2).
REM The finished app will be a single .exe; this sets up Python packages on first run.
setlocal
cd /d "%~dp0"
title Igloo Expense Manager

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python 3.10 or newer is required for this preview. Install it from https://www.python.org/downloads/windows/
  echo and tick "Add python.exe to PATH" during setup, then run this again.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo First run: setting up a private Python environment in this folder. This takes a few minutes...
  %PY% -m venv .venv || goto :fail
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt -r requirements-web.txt || goto :fail
".venv\Scripts\python.exe" -c "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('PySide6') else 1)" || goto :fail

start "" ".venv\Scripts\pythonw.exe" -m igloo_app
exit /b 0

:fail
echo.
echo Setup failed. See the messages above, or send the log folder %%LOCALAPPDATA%%\IglooExpenseManager\logs to IT.
pause
exit /b 1

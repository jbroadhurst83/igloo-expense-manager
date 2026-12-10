@echo off
REM Igloo Expense Manager - Perk probe.
REM Double-click to sign in and write the capability report.
REM Or from a Command Prompt:  run-probe.bat <command>   (e.g. login, report, whoami)
setlocal
cd /d "%~dp0"
title Igloo Expense Manager - Perk probe

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python 3.10 or newer is required. Install it from https://www.python.org/downloads/windows/
  echo and tick "Add python.exe to PATH" during setup, then run this again.
  goto :end
)

if not exist ".venv\Scripts\python.exe" (
  echo First run: setting up a private Python environment in this folder. This takes about a minute...
  %PY% -m venv .venv || goto :fail
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt || goto :fail
  echo Setup complete.
  echo.
)

if "%~1"=="" goto :guided
".venv\Scripts\python.exe" -m igloo_perk %*
if errorlevel 1 goto :fail
goto :end

:guided
echo Step 1 of 2: checking your Perk sign-in.
echo.
".venv\Scripts\python.exe" -m igloo_perk whoami 2>nul
if errorlevel 1 (
  echo Not signed in yet. Your browser will open; sign in to Perk as normal.
  ".venv\Scripts\python.exe" -m igloo_perk login || goto :fail
)
echo.
echo Step 2 of 2: reading what Perk exposes (read-only, nothing is created).
echo.
".venv\Scripts\python.exe" -m igloo_perk report || goto :fail
echo.
echo Done. Opening the output folder - please send REPORT.md and tools.json from the newest subfolder.
start "" "%~dp0perk-probe-output"
goto :end

:fail
echo.
echo Something went wrong. Please copy everything in this window and send it over.

:end
echo.
pause

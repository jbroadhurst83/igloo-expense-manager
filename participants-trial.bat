@echo off
REM LIVE TEST: adds one colleague as a participant on your test draft (Xajv4xQhAb)
REM through the Perk web form, clicks Save draft, then checks via the official connection.
REM Never submits.
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run run-probe.bat once first to set things up.
  goto :end
)
".venv\Scripts\python.exe" -c "import playwright" 2>nul || (
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q playwright || goto :end
)
set /p EMAIL=Colleague's Perk email to add as participant: 
".venv\Scripts\python.exe" -m igloo_perk participants-trial --add "%EMAIL%"
start "" "%~dp0perk-probe-output"
:end
echo.
pause

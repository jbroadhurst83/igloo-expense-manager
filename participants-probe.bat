@echo off
REM READ-ONLY: opens your test draft in Edge, looks at the Participants picker,
REM types a search, records the suggestions, and closes it WITHOUT selecting or saving.
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run run-probe.bat once first to set things up.
  goto :end
)
".venv\Scripts\python.exe" -c "import playwright" 2>nul || (
  echo Installing the browser automation library ^(one time^)...
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q playwright || goto :end
)
set /p SEARCH=Type part of a colleague's name to search for (e.g. a surname), then Enter: 
".venv\Scripts\python.exe" -m igloo_perk participants-probe --search "%SEARCH%"
start "" "%~dp0perk-probe-output"
:end
echo.
pause

@echo off
REM LIVE TEST: drag ONE receipt file onto this file.
REM Creates ONE draft expense in your Perk account, sets the Payment method tag to
REM "Company Credit Card" and a test comment. Never submits. Delete it in Perk afterwards.
setlocal
cd /d "%~dp0"
if "%~1"=="" (
  echo Drag a receipt file ^(PDF, JPG, PNG, HEIC^) onto trial-upload.bat.
  goto :end
)
if not exist ".venv\Scripts\python.exe" (
  echo Run run-probe.bat once first to set things up.
  goto :end
)
".venv\Scripts\python.exe" -m igloo_perk trial-upload "%~1" --tag 781667f6-9229-4720-9dd8-6cf4ffe18360=37e9ffe1-7059-4ac9-a412-9e126522134f --comment "Igloo Expense Manager test - please delete"
start "" "%~dp0perk-probe-output"
:end
echo.
pause

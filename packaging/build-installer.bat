@echo off
REM Builds packaging\dist\IglooExpenseManager-Setup-<version>.exe on a Windows PC.
REM Needs Python 3.12 (py launcher) and Inno Setup 6 (https://jrsoftware.org/isdl.php).
REM Optional: set ANDROID_APP_URL=https://... first, to put the phone app QR code in the installer.
setlocal
cd /d "%~dp0\.."

set "PY=py -3.12"
%PY% --version >nul 2>nul || set "PY=py -3"
if not exist ".build-venv\Scripts\python.exe" %PY% -m venv .build-venv || goto :fail
set "VPY=.build-venv\Scripts\python.exe"
%VPY% -m pip install --disable-pip-version-check -q -r requirements.txt -r requirements-web.txt -r packaging\requirements-build.txt || goto :fail

if defined ANDROID_APP_URL (
  %VPY% packaging\make_assets.py --android-url "%ANDROID_APP_URL%" || goto :fail
) else (
  %VPY% packaging\make_assets.py || goto :fail
)
set /p APPVER=<packaging\build\version.txt
set /p APKURL=<packaging\build\android-url.txt

%VPY% -m PyInstaller --noconfirm --clean --distpath packaging\dist --workpath packaging\build\pyinstaller packaging\igloo-expense-manager.spec || goto :fail

set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
  echo Inno Setup 6 was not found. Install it from https://jrsoftware.org/isdl.php and run this again.
  goto :fail
)
"%ISCC%" /Q "/DAppVersion=%APPVER%" "/DAndroidUrl=%APKURL%" packaging\installer.iss || goto :fail
echo.
echo Done: packaging\dist\IglooExpenseManager-Setup-%APPVER%.exe
exit /b 0

:fail
echo Build failed. See the messages above.
exit /b 1

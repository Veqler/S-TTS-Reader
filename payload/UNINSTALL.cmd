@echo off
setlocal
cd /d "%~dp0"
set PYTHONDONTWRITEBYTECODE=1
if not exist "reader\runtime\python.exe" (
  echo Portable reader runtime is missing.
  pause
  exit /b 1
)
"reader\runtime\python.exe" "release_installer.py" uninstall
set "status=%errorlevel%"
if not "%status%"=="0" pause
exit /b %status%

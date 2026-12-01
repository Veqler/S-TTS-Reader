@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONDONTWRITEBYTECODE=1
"%~dp0runtime\python.exe" "%~dp0release_service.py" --app "%~dp0."
set "status=%errorlevel%"
if not "%status%"=="0" pause
exit /b %status%

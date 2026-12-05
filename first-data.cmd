@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
cd /d "%~dp0"
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo Project Python not found. Keep this file inside the project folder.
    pause
    exit /b 1
)
"%~dp0.venv\Scripts\python.exe" "%~dp0scripts\01_check_data.py"
set "CHECK_EXIT=%ERRORLEVEL%"
if not "%CHECK_EXIT%"=="0" echo Data check failed. Keep this window open and copy the error message.
echo.
pause
exit /b %CHECK_EXIT%

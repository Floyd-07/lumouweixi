@echo off
cd /d "%~dp0"
"%~dp0.venv\Scripts\python.exe" -m jupyterlab --ServerApp.ip=127.0.0.1
if errorlevel 1 pause

@echo off
cd /d "%~dp0"
set "PATH=%~dp0.venv\Scripts;%LOCALAPPDATA%\Programs\LuMouTools\node-v26.14.0-win-x64;%APPDATA%\npm;C:\Program Files\Git\cmd;%PATH%"
start "" "%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe" --locale zh-cn "%~dp0."
@echo off
setlocal
cd /d "%~dp0"
set "PATH=%~dp0.tools\node-v24.21.0-win-x64;%PATH%"
call scripts\node.cmd .tools\node-v24.21.0-win-x64\node_modules\npm\bin\npm-cli.js run build
exit /b %errorlevel%

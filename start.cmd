@echo off
setlocal
cd /d "%~dp0"
call scripts\node.cmd scripts\serve.mjs
exit /b %errorlevel%

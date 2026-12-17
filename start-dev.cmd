@echo off
setlocal
cd /d "%~dp0"
call scripts\node.cmd scripts\dev.mjs
exit /b %errorlevel%

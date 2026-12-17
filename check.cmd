@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
.venv\Scripts\python.exe -m unittest discover -s tests -v
if errorlevel 1 exit /b 1
call scripts\node.cmd node_modules\typescript\bin\tsc --noEmit
exit /b %errorlevel%

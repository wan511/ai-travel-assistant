@echo off
setlocal
cd /d "%~dp0"
node scripts\check-stopped.mjs
if not "%errorlevel%"=="0" exit /b 1
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"
if errorlevel 1 (
  echo Python 3.11 or later is required.
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
  if errorlevel 1 exit /b 1
)
.venv\Scripts\python.exe -m pip install -r requirements.txt --disable-pip-version-check --no-cache-dir
if not "%errorlevel%"=="0" exit /b 1
node scripts\setup-node.mjs
if not "%errorlevel%"=="0" exit /b 1
set "PATH=%~dp0.tools\node-v24.21.0-win-x64;%PATH%"
call scripts\node.cmd .tools\node-v24.21.0-win-x64\node_modules\npm\bin\npm-cli.js ci
if not "%errorlevel%"=="0" exit /b 1
if not exist node_modules\vite\bin\vite.js exit /b 1
if not exist .env copy .env.example .env >nul
echo Setup complete. Run start-dev.cmd to start.
exit /b 0

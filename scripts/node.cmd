@echo off
setlocal
set "PROJECT_NODE=%~dp0..\.tools\node-v24.21.0-win-x64\node.exe"
if not exist "%PROJECT_NODE%" (
  echo Project Node.js is missing. Run setup.cmd first.
  exit /b 1
)
"%PROJECT_NODE%" %*
exit /b %errorlevel%

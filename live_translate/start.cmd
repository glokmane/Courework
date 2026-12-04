@echo off
setlocal
pushd "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Create the virtual environment and install the dependencies first. See README.md.
  popd
  exit /b 1
)
".venv\Scripts\python.exe" -m translator %*
set "launcher_status=%errorlevel%"
popd
exit /b %launcher_status%

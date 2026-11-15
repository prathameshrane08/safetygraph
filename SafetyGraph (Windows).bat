@echo off
rem Double-click to install (first time) and start SafetyGraph on Windows.
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo SafetyGraph needs Python 3.10 or newer. Install it from https://www.python.org/downloads/ and run this again.
  pause
  exit /b 1
)
if not exist .venv\Scripts\python.exe (
  echo Installing SafetyGraph, about a minute...
  py -3 -m venv .venv || goto :fail
  .venv\Scripts\python -m pip install -q -e . || goto :fail
)
echo Starting SafetyGraph. Your browser will open. Close this window to stop it.
.venv\Scripts\safetygraph app
exit /b 0
:fail
echo Installation failed. See the messages above.
pause
exit /b 1

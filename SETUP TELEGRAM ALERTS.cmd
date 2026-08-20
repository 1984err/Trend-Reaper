@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Trend Reaper is not set up yet. Run SETUP TREND REAPER.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" tools\configure_telegram.py
pause

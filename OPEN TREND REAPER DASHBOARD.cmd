@echo off
setlocal
cd /d "%~dp0dashboard"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\open_dashboard.ps1"

if errorlevel 1 (
  echo.
  echo Trend Reaper could not start. Keep this window open and report the message above.
  pause
)

endlocal

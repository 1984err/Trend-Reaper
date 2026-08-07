@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\setup_trend_reaper.ps1"
if errorlevel 1 (
  echo.
  echo Setup failed. Keep this window open and read the error above.
  pause
) else (
  echo.
  echo Setup completed successfully.
  pause
)
endlocal

@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\install_windows_task.ps1"
if errorlevel 1 (
  echo.
  echo Scheduler installation failed. Keep this window open and read the error above.
  pause
) else (
  echo.
  echo Hourly collection is enabled.
  pause
)
endlocal

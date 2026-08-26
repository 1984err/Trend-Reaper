$ErrorActionPreference = "Stop"

$taskName = "Trend Reaper Market Internals"
$legacyTaskName = "Trend Reaper Hourly Market Snapshot"
$legacyFastTaskName = "Trend Reaper Fast Telegram Alerts"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$runner = Join-Path $projectRoot "tools\run_hourly_collector.ps1"
$venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    throw "The Trend Reaper virtual environment is missing. Run SETUP TREND REAPER.cmd first."
}

& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $runner -VerifyOnly
if ($LASTEXITCODE -ne 0) { throw "The hourly collector environment failed verification." }

$arguments = "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$runner`""
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arguments -WorkingDirectory $projectRoot
$now = Get-Date
$nextRun = $now.AddMinutes(1)
$trigger = New-ScheduledTaskTrigger -Once -At $nextRun -RepetitionInterval (New-TimeSpan -Minutes 15) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

if (Get-ScheduledTask -TaskName $legacyTaskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $legacyTaskName -Confirm:$false
}
if (Get-ScheduledTask -TaskName $legacyFastTaskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $legacyFastTaskName -Confirm:$false
}
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description "Collects Trend Reaper market internals every 15 minutes without AI calls." -Force | Out-Null
$info = Get-ScheduledTaskInfo -TaskName $taskName
Write-Output "Windows task installed: $taskName"
Write-Output "Next run: $($info.NextRunTime)"

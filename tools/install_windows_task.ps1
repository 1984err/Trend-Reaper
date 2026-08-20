$ErrorActionPreference = "Stop"

$taskName = "Trend Reaper Hourly Market Snapshot"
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
$nextHour = $now.Date.AddHours($now.Hour + 1)
$trigger = New-ScheduledTaskTrigger -Once -At $nextHour -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description "Collects Trend Reaper market snapshots hourly without AI tokens." -Force | Out-Null
$info = Get-ScheduledTaskInfo -TaskName $taskName
Write-Output "Windows task installed: $taskName"
Write-Output "Next run: $($info.NextRunTime)"

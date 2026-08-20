param(
    [switch]$VerifyOnly
)

$ErrorActionPreference = "Stop"

# Yield CPU to the user's interactive applications. Child Python processes
# inherit this priority class on Windows.
try {
    [System.Diagnostics.Process]::GetCurrentProcess().PriorityClass = "BelowNormal"
}
catch {
    # Collection remains safe if Windows refuses a priority change.
}

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$logDirectory = Join-Path $projectRoot "data\collector\logs"
$pythonPath = Join-Path $projectRoot ".venv\Scripts\python.exe"
$collectorPath = Join-Path $projectRoot "tools\collect_extremes.py"

if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw "Trend Reaper Python runtime was not found: $pythonPath"
}
if (-not (Test-Path -LiteralPath $collectorPath -PathType Leaf)) {
    throw "Collector was not found: $collectorPath"
}

$env:PYTHONPATH = Join-Path $projectRoot "src"
Set-Location -LiteralPath $projectRoot

if ($VerifyOnly) {
    & $pythonPath -c "import pandas, trend_reaper; print('Trend Reaper runtime verified')"
    if ($LASTEXITCODE -ne 0) { throw "Python dependency verification failed." }
    exit 0
}

New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
$startedAt = Get-Date
$stamp = $startedAt.ToString("yyyy-MM-dd_HH-mm-ss")
$logPath = Join-Path $logDirectory "$stamp.log"

try {
    "[$($startedAt.ToString('o'))] Trend Reaper collection started" | Set-Content -LiteralPath $logPath -Encoding UTF8
    # Native stderr is represented as PowerShell error records. Temporarily
    # continue through those records so the entire Python traceback reaches
    # the log before the exit code is evaluated.
    $ErrorActionPreference = "Continue"
    & $pythonPath $collectorPath 2>&1 | Out-File -LiteralPath $logPath -Append -Encoding utf8
    $collectorExitCode = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    if ($collectorExitCode -ne 0) {
        throw "Collector exited with code $collectorExitCode; full traceback is in $logPath"
    }
    "[$((Get-Date).ToString('o'))] Trend Reaper collection completed" | Add-Content -LiteralPath $logPath -Encoding UTF8
    Set-Content -LiteralPath (Join-Path $logDirectory "last-success.txt") -Value (Get-Date).ToString("o") -Encoding UTF8
    exit 0
}
catch {
    "[$((Get-Date).ToString('o'))] ERROR: $($_.Exception.Message)" | Add-Content -LiteralPath $logPath -Encoding UTF8
    Set-Content -LiteralPath (Join-Path $logDirectory "last-failure.txt") -Value "$(Get-Date -Format o) $($_.Exception.Message)" -Encoding UTF8
    exit 1
}
finally {
    # Keep roughly one month of hourly logs and prevent unbounded disk growth.
    Get-ChildItem -LiteralPath $logDirectory -Filter "*.log" -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending |
        Select-Object -Skip 750 |
        Remove-Item -Force -ErrorAction SilentlyContinue
}

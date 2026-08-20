$ErrorActionPreference = "Stop"

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$exportRoot = Join-Path $projectRoot "github-package"
$packageRoot = Join-Path $exportRoot "trend-reaper"
$gitDirectory = Join-Path $packageRoot ".git"

# The destination is fixed beneath this project. Never accept a caller-provided
# deletion target.
if (-not $exportRoot.StartsWith($projectRoot, [StringComparison]::OrdinalIgnoreCase)) {
    throw "Unsafe export path: $exportRoot"
}

# Refresh only the exported files. Never remove or recreate `.git`; this keeps
# the user's commit history, remote, branch, and Windows ownership intact.
New-Item -ItemType Directory -Path $packageRoot -Force | Out-Null
Get-ChildItem -LiteralPath $packageRoot -Force |
    Where-Object { $_.Name -ne ".git" } |
    Remove-Item -Recurse -Force

$files = @(
    ".env.example",
    ".gitignore",
    "INSTALL HOURLY COLLECTION.cmd",
    "INSTALL FAST TELEGRAM ALERTS.cmd",
    "OPEN TREND REAPER DASHBOARD.cmd",
    "README.md",
    "SETUP TREND REAPER.cmd",
    "SETUP TELEGRAM ALERTS.cmd",
    "SECURITY.md",
    "pyproject.toml",
    "docs\research_log.md",
    "docs\security_audit.md",
    "tools\check_candidate_stability.py",
    "tools\analyze_reversal_speed.py",
    "tools\alert_rule_server.py",
    "tools\configure_telegram.py",
    "tools\backfill_current_rules.py",
    "tools\build_github_package.ps1",
    "tools\collect_extremes.py",
    "tools\export_dashboard.py",
    "tools\open_dashboard.ps1",
    "tools\install_windows_task.ps1",
    "tools\install_fast_alert_task.ps1",
    "tools\refresh_latest_context.py",
    "tools\run_pattern_grid.py",
    "tools\run_hourly_collector.ps1",
    "tools\run_fast_alert_monitor.py",
    "tools\run_fast_alert_monitor.ps1",
    "tools\run-fast-alert-hidden.vbs",
    "tools\setup_trend_reaper.ps1",
    "src\trend_reaper\__init__.py",
    "src\trend_reaper\alert_rules.py",
    "src\trend_reaper\backtest.py",
    "src\trend_reaper\cli.py",
    "src\trend_reaper\config.py",
    "src\trend_reaper\dashboard_export.py",
    "src\trend_reaper\evaluation.py",
    "src\trend_reaper\fast_monitor.py",
    "src\trend_reaper\hermes_analyst.py",
    "src\trend_reaper\retrospective.py",
    "src\trend_reaper\data.py",
    "src\trend_reaper\indicators.py",
    "src\trend_reaper\learning_engine.py",
    "src\trend_reaper\market_clients.py",
    "src\trend_reaper\market_context.py",
    "src\trend_reaper\notifications.py",
    "src\trend_reaper\paper_simulator.py",
    "src\trend_reaper\pattern_funnel.py",
    "src\trend_reaper\prospective_scenarios.py",
    "src\trend_reaper\research.py",
    "src\trend_reaper\settings.py",
    "src\trend_reaper\snapshot_store.py",
    "src\trend_reaper\strategy.py",
    "src\trend_reaper\universe.py",
    "tests\test_collector.py",
    "tests\test_engine.py",
    "tests\test_hermes_analyst.py",
    "dashboard\.gitignore",
    "dashboard\.openai\hosting.json",
    "dashboard\app\Dashboard.tsx",
    "dashboard\app\CandidateMonitor.tsx",
    "dashboard\app\candidateCore.ts",
    "dashboard\app\AppNav.tsx",
    "dashboard\app\analyst\page.tsx",
    "dashboard\app\analyst\Analyst.tsx",
    "dashboard\app\chatgpt-auth.ts",
    "dashboard\app\globals.css",
    "dashboard\app\layout.tsx",
    "dashboard\app\page.tsx",
    "dashboard\app\research\page.tsx",
    "dashboard\app\research\ResearchLab.tsx",
    "dashboard\app\simulator\page.tsx",
    "dashboard\app\simulator\ScenarioSimulator.tsx",
    "dashboard\build\sites-vite-plugin.ts",
    "dashboard\eslint.config.mjs",
    "dashboard\next-env.d.ts",
    "dashboard\next.config.ts",
    "dashboard\package.json",
    "dashboard\README.md",
    "dashboard\package-lock.json",
    "dashboard\postcss.config.mjs",
    "dashboard\public\data\dashboard.json",
    "dashboard\public\data\scenarios.json",
    "dashboard\public\favicon.svg",
    "dashboard\public\trend-reaper-brand.png",
    "dashboard\tests\rendered-html.test.mjs",
    "dashboard\tsconfig.json",
    "dashboard\vite.config.ts",
    "dashboard\worker\index.ts"
)

foreach ($relativePath in $files) {
    $source = Join-Path $projectRoot $relativePath
    if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
        throw "Required package file is missing: $relativePath"
    }
    $destination = Join-Path $packageRoot $relativePath
    $destinationDirectory = Split-Path -Parent $destination
    New-Item -ItemType Directory -Path $destinationDirectory -Force | Out-Null
    Copy-Item -LiteralPath $source -Destination $destination -Force
}

$forbiddenNames = Get-ChildItem -LiteralPath $packageRoot -Recurse -Force | Where-Object {
    $_.Name -match '^\.env\.' -and $_.Name -ne '.env.example' -or
    $_.Extension -match '^\.(db|pem|key|pfx|p12|xlsx|xls)$' -or
    ($_.Name -eq '.git' -and $_.FullName -ne (Join-Path $packageRoot '.git'))
}
if ($forbiddenNames) {
    throw "Unsafe files found in export: $($forbiddenNames.FullName -join ', ')"
}

$credentialPattern = '(?i)(CG-[A-Za-z0-9]{16,}|(?:api[_-]?key|secret|password|private[_-]?key)\s*[=:]\s*["'']?[^\s"'']{8,})'
$credentialHits = Get-ChildItem -LiteralPath $packageRoot -Recurse -File | Where-Object {
    $_.FullName -notlike "$gitDirectory\*" -and
    $_.FullName -ne (Join-Path $packageRoot "tools\build_github_package.ps1")
} | Select-String -Pattern $credentialPattern
$allowedEmptyExample = $credentialHits | Where-Object {
    -not (
        ($_.Path -like "*\.env.example" -and $_.Line -match '^COINGECKO_API_KEY=$') -or
        ($_.Path -like "*\tests\*" -and $_.Line -match 'COINGECKO_API_KEY=test-key')
    )
}
if ($allowedEmptyExample) {
    throw "Possible credential found in export: $($allowedEmptyExample.Path -join ', ')"
}

$report = @"
Trend Reaper GitHub package
Generated: $(Get-Date -Format o)
Files: $($files.Count)
Secrets included: no
Local databases included: no
Personal spreadsheets included: no
Generated logs/builds included: no
Live trading capability: no
Dashboard network binding: 127.0.0.1 only
"@
Set-Content -LiteralPath (Join-Path $exportRoot "SECURITY-REPORT.txt") -Value $report -Encoding UTF8

Write-Output "Safe GitHub package created at:"
Write-Output $packageRoot
Write-Output "Security report:"
Write-Output (Join-Path $exportRoot "SECURITY-REPORT.txt")

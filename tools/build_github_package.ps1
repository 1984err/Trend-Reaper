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
    "INSTALL MARKET INTERNALS.cmd",
    "OPEN TREND REAPER DASHBOARD.cmd",
    "README.md",
    "SETUP TREND REAPER.cmd",
    "SECURITY.md",
    "pyproject.toml",
    "docs\research_log.md",
    "docs\research_charter.md",
    "docs\token_transition_contract.json",
    "docs\legacy_research_archive.json",
    "docs\security_audit.md",
    "tools\alert_rule_server.py",
    "tools\audit_extreme_ledger.py",
    "tools\build_github_package.ps1",
    "tools\collect_extremes.py",
    "tools\build_major_trend_history.py",
    "tools\build_extreme_pre_exit_paths.py",
    "tools\build_token_state_history.py",
    "tools\build_transition_registry.py",
    "tools\build_transition_features.py",
    "tools\build_transition_discovery.py",
    "tools\build_transition_validation.py",
    "tools\export_dashboard.py",
    "tools\open_dashboard.ps1",
    "tools\install_windows_task.ps1",
    "tools\refresh_latest_context.py",
    "tools\repair_directional_classifications.py",
    "tools\migrate_24h_7d_research.py",
    "tools\run_pattern_grid.py",
    "tools\run_hourly_collector.ps1",
    "tools\setup_trend_reaper.ps1",
    "src\trend_reaper\__init__.py",
    "src\trend_reaper\alert_rules.py",
    "src\trend_reaper\backtest.py",
    "src\trend_reaper\candidates.py",
    "src\trend_reaper\cli.py",
    "src\trend_reaper\config.py",
    "src\trend_reaper\dashboard_export.py",
    "src\trend_reaper\evaluation.py",
    "src\trend_reaper\extreme_turning_points.py",
    "src\trend_reaper\fast_monitor.py",
    "src\trend_reaper\hermes_analyst.py",
    "src\trend_reaper\retrospective.py",
    "src\trend_reaper\data.py",
    "src\trend_reaper\indicators.py",
    "src\trend_reaper\learning_engine.py",
    "src\trend_reaper\market_clients.py",
    "src\trend_reaper\market_context.py",
    "src\trend_reaper\market_internals.py",
    "src\trend_reaper\metric_integrity.py",
    "src\trend_reaper\major_trend.py",
    "src\trend_reaper\market_state.py",
    "src\trend_reaper\market_dashboard_export.py",
    "src\trend_reaper\trend_model.py",
    "src\trend_reaper\token_state_history.py",
    "src\trend_reaper\token_transition_registry.py",
    "src\trend_reaper\transition_features.py",
    "src\trend_reaper\transition_discovery.py",
    "src\trend_reaper\transition_validation.py",
    "src\trend_reaper\research_memory.py",
    "src\trend_reaper\research_charter.py",
    "src\trend_reaper\research_archive.py",
    "src\trend_reaper\notifications.py",
    "src\trend_reaper\paper_simulator.py",
    "src\trend_reaper\pattern_funnel.py",
    "src\trend_reaper\prospective_scenarios.py",
    "src\trend_reaper\research.py",
    "src\trend_reaper\settings.py",
    "src\trend_reaper\snapshot_store.py",
    "src\trend_reaper\strategy.py",
    "src\trend_reaper\structure_alerts.py",
    "src\trend_reaper\universe.py",
    "tests\test_collector.py",
    "tests\test_candidates.py",
    "tests\test_engine.py",
    "tests\test_extreme_turning_points.py",
    "tests\test_hermes_analyst.py",
    "tests\test_market_internals.py",
    "tests\test_market_context.py",
    "tests\test_market_state.py",
    "tests\test_research_memory.py",
    "tests\test_research_charter.py",
    "tests\test_research_archive.py",
    "tests\test_structure_alerts.py",
    "tests\test_trend_model.py",
    "tests\test_token_state_history.py",
    "tests\test_token_transition_registry.py",
    "tests\test_transition_features.py",
    "tests\test_transition_discovery.py",
    "tests\test_transition_validation.py",
    "data\research\major_trend_historical_features.json",
    "dashboard\.gitignore",
    "dashboard\.openai\hosting.json",
    "dashboard\app\Dashboard.tsx",
    "dashboard\app\AppNav.tsx",
    "dashboard\app\analyst\page.tsx",
    "dashboard\app\analyst\Analyst.tsx",
    "dashboard\app\behavior\page.tsx",
    "dashboard\app\behavior\Behavior.tsx",
    "dashboard\app\chatgpt-auth.ts",
    "dashboard\app\controlled-tests.css",
    "dashboard\app\globals.css",
    "dashboard\app\layout.tsx",
    "dashboard\app\page.tsx",
    "dashboard\app\research\page.tsx",
    "dashboard\app\research\ResearchLab.tsx",
    "dashboard\build\sites-vite-plugin.ts",
    "dashboard\eslint.config.mjs",
    "dashboard\next-env.d.ts",
    "dashboard\next.config.ts",
    "dashboard\package.json",
    "dashboard\README.md",
    "dashboard\package-lock.json",
    "dashboard\postcss.config.mjs",
    "dashboard\public\data\dashboard.json",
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

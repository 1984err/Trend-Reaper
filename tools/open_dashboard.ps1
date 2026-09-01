$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$dashboardRoot = Join-Path $projectRoot "dashboard"
$dashboardUrl = "http://127.0.0.1:3010/"
$lockPath = Join-Path $dashboardRoot ".vinext\dev\lock.json"
$cliPath = Join-Path $dashboardRoot "node_modules\vinext\dist\cli.js"
$pythonPath = Join-Path $projectRoot ".venv\Scripts\python.exe"
$ruleServerPath = Join-Path $projectRoot "tools\alert_rule_server.py"

function Test-Dashboard {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $dashboardUrl -TimeoutSec 2
        return $response.StatusCode -eq 200
    }
    catch {
        return $false
    }
}

if (-not (Test-Dashboard)) {
    # Replace only unhealthy vinext processes launched from this exact project.
    # A process can keep the port open while returning HTTP 500, which otherwise
    # makes vinext silently choose a different port that this launcher never uses.
    Get-CimInstance Win32_Process -Filter "Name = 'node.exe'" -ErrorAction SilentlyContinue |
        Where-Object {
            $_.CommandLine -and
            $_.CommandLine.IndexOf($cliPath, [StringComparison]::OrdinalIgnoreCase) -ge 0 -and
            $_.CommandLine -match '\bdev\b'
        } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

    if (Test-Path -LiteralPath $lockPath) {
        # A PID can be reused by Windows after the original server exits. The
        # loopback health check above is the authority: if nothing answers,
        # this project-local lock is stale and may be removed safely.
        Remove-Item -LiteralPath $lockPath -Force -ErrorAction SilentlyContinue
    }

    if (-not (Test-Path -LiteralPath $cliPath)) {
        throw "Dashboard dependencies are missing. The expected launcher was not found at: $cliPath"
    }

    $nodePath = (Get-Command node.exe -ErrorAction Stop).Source
    $startInfo = [System.Diagnostics.ProcessStartInfo]::new()
    $startInfo.FileName = $nodePath
    # Bind only to the loopback interface. Other devices cannot reach this
    # development dashboard through the LAN.
    $startInfo.Arguments = "`"$cliPath`" dev --host 127.0.0.1 --port 3010"
    $startInfo.WorkingDirectory = $dashboardRoot
    $startInfo.UseShellExecute = $true
    $startInfo.WindowStyle = [System.Diagnostics.ProcessWindowStyle]::Minimized
    [void][System.Diagnostics.Process]::Start($startInfo)

    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        Start-Sleep -Seconds 1
        if (Test-Dashboard) {
            $ready = $true
            break
        }
    }

    if (-not $ready) {
        throw "Dashboard did not become ready at $dashboardUrl"
    }
}

# The rule editor is loopback-only and accepts requests only from this local
# dashboard origin. Starting a second copy simply fails without affecting the UI.
$ruleServerReachable = $false
try {
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:3011/health" -Headers @{ Origin = "http://127.0.0.1:3010" } -TimeoutSec 1
    $ruleServerReachable = $health.service -eq "trend-reaper-analyst" -and $health.schemaVersion -eq 7 -and $health.activeContract -eq "extreme-turning-point-v1" -and $health.evidenceSchema -eq 12
} catch {}
if (-not $ruleServerReachable -and (Test-Path -LiteralPath $pythonPath) -and (Test-Path -LiteralPath $ruleServerPath)) {
    # Replace only an outdated copy of this exact loopback helper.
    Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($ruleServerPath, [StringComparison]::OrdinalIgnoreCase) -ge 0 } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Process -FilePath $pythonPath -ArgumentList "`"$ruleServerPath`"" -WorkingDirectory $projectRoot -WindowStyle Hidden
}

Start-Process $dashboardUrl

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$dashboardRoot = Join-Path $projectRoot "dashboard"
$dashboardUrl = "http://127.0.0.1:3010/"
$lockPath = Join-Path $dashboardRoot ".vinext\dev\lock.json"
$cliPath = Join-Path $dashboardRoot "node_modules\vinext\dist\cli.js"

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
    if (Test-Path -LiteralPath $lockPath) {
        try {
            $lock = Get-Content -LiteralPath $lockPath -Raw | ConvertFrom-Json
            $lockedProcess = Get-Process -Id $lock.pid -ErrorAction SilentlyContinue
            if ($null -eq $lockedProcess) {
                Remove-Item -LiteralPath $lockPath -Force
            }
        }
        catch {
            Remove-Item -LiteralPath $lockPath -Force -ErrorAction SilentlyContinue
        }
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

Start-Process $dashboardUrl

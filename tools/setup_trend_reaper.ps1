$ErrorActionPreference = "Stop"

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$venvPath = Join-Path $projectRoot ".venv"
$venvPython = Join-Path $venvPath "Scripts\python.exe"
$dashboardRoot = Join-Path $projectRoot "dashboard"

Set-Location -LiteralPath $projectRoot

if (-not (Test-Path -LiteralPath $venvPython)) {
    $basePython = $null
    if ($env:TREND_REAPER_PYTHON -and (Test-Path -LiteralPath $env:TREND_REAPER_PYTHON)) {
        $basePython = $env:TREND_REAPER_PYTHON
    }
    elseif (Get-Command py.exe -ErrorAction SilentlyContinue) {
        $basePython = "py.exe"
    }
    elseif (Get-Command python.exe -ErrorAction SilentlyContinue) {
        $basePython = (Get-Command python.exe).Source
    }
    else {
        throw "Python 3.11 or newer is required. Install Python, then run setup again."
    }

    if ($basePython -eq "py.exe") {
        & $basePython -3.11 -m venv $venvPath
    }
    else {
        & $basePython -c "import sys; assert sys.version_info >= (3,11), 'Python 3.11 or newer is required'"
        if ($LASTEXITCODE -ne 0) { throw "Python 3.11 or newer is required." }
        & $basePython -m venv $venvPath
    }
    if ($LASTEXITCODE -ne 0) { throw "Could not create the Python virtual environment." }
}

& $venvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "Could not update pip." }
& $venvPython -m pip install -e $projectRoot
if ($LASTEXITCODE -ne 0) { throw "Could not install Trend Reaper Python dependencies." }

$npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $npm) {
    throw "Node.js 22.13 or newer is required for the dashboard. Install Node.js, then run setup again."
}
Push-Location $dashboardRoot
try {
    & $npm.Source install
    if ($LASTEXITCODE -ne 0) { throw "Could not install dashboard dependencies." }
}
finally {
    Pop-Location
}

$localEnvironment = Join-Path $projectRoot ".env.local"
$environmentExample = Join-Path $projectRoot ".env.example"
if (-not (Test-Path -LiteralPath $localEnvironment)) {
    Copy-Item -LiteralPath $environmentExample -Destination $localEnvironment
    Write-Output "Created .env.local. Add your CoinGecko Demo API key before collecting data."
}
else {
    Write-Output "Existing .env.local preserved without reading or modifying it."
}

$env:PYTHONPATH = Join-Path $projectRoot "src"
& $venvPython -m unittest discover -s tests -q
if ($LASTEXITCODE -ne 0) { throw "Trend Reaper tests failed." }

Write-Output "Trend Reaper setup is complete."
Write-Output "Dashboard launcher: OPEN TREND REAPER DASHBOARD.cmd"
Write-Output "Market-internals scheduler: INSTALL MARKET INTERNALS.cmd"

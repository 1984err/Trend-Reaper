# Trend Reaper

Trend Reaper is a mechanical market-research and paper-simulation system. It
collects point-in-time data, measures what happened afterward, and tests fixed
rules without placing live orders.

## What it currently does

- Finds CoinGecko winners and losers that are tradable on Hyperliquid.
- Stores hourly snapshots in a local SQLite database.
- Labels forward returns after 1h, 4h, 8h, 24h, 72h, and 7 days.
- Paper-tests loser rebound longs against loser continuation shorts.
- Stores BTC, S&P 500, VIX, and US 10-year yield market context.
- Displays collection health and research results in a local dashboard.

Trend Reaper does not place orders, hold exchange credentials, or access a
wallet. Current results are research hypotheses, not validated trading advice.

## Requirements

- Windows 10 or 11
- Python 3.11 or newer
- Node.js 22.13 or newer
- A free CoinGecko Demo API key
- Internet access for CoinGecko, Hyperliquid, and market-context feeds

## First-time setup

1. Download or clone this repository.
2. Double-click `SETUP TREND REAPER.cmd`.
3. Wait for Python and dashboard dependencies to install.
4. Open `.env.local` and add your CoinGecko key:

   ```text
   COINGECKO_API_KEY=
   ```

   Paste your key after the equals sign and save the file.

The setup creates a private `.venv` inside the project. Git ignores `.venv` and
`.env.local`; neither should be uploaded.

## Enable hourly collection

After setup and key configuration, double-click:

`INSTALL HOURLY COLLECTION.cmd`

This registers `Trend Reaper Hourly Market Snapshot` in Windows Task Scheduler.
It runs at the next full hour and every hour afterward using limited privileges.
It does not use Codex or AI tokens.

The computer must be on and the Windows account must be signed in. A missed run
is started when Windows becomes available, but missed historical snapshots cannot
be reconstructed exactly.

## Open the dashboard

Double-click:

`OPEN TREND REAPER DASHBOARD.cmd`

The dashboard starts locally at `http://127.0.0.1:3010/` and opens in the default
browser. It binds only to this computer and is not exposed to the local network.

Dashboard sections:

- **Matched Markets:** CoinGecko assets also tradable on Hyperliquid.
- **Valid Snapshots:** Complete scheduled market observations.
- **Labelled Outcomes:** Snapshots old enough to measure a forward result.
- **Paper Positions:** Simulated loser-response trades using no real money.

## Current paper experiment

A qualifying signal must be:

- A top-20 CoinGecko daily loser
- Down at least 8% over 24 hours
- Above the configured CoinGecko and Hyperliquid volume minimums
- Tradable on Hyperliquid

The simulator opens opposite $100 synthetic hypotheses at the following hourly
snapshot: rebound long and continuation short. Each uses a 5% target, 8% stop,
and 72-hour timeout. BTC and traditional-market context is recorded for later
analysis but does not currently control entries.

## Manual commands

Run one collection:

```powershell
.\.venv\Scripts\python.exe tools\collect_extremes.py
```

Run Python tests:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Build and test the dashboard:

```powershell
cd dashboard
npm run build
node --test tests\rendered-html.test.mjs
```

## Local data and logs

- Database: `data\collector\extremes.db`
- Scheduler logs: `data\collector\logs`
- Dashboard snapshot: `dashboard\public\data\dashboard.json`

The database and logs are intentionally excluded from GitHub. To move existing
research history to another private machine, copy `extremes.db` separately while
the collector is not running. A normal Git clone starts with an empty database.

## Publishing safely

Run:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools\build_github_package.ps1
```

Publish only `github-package\trend-reaper`, not the private working directory.
The exporter excludes credentials, databases, logs, personal analysis, caches,
and generated builds.

See `SECURITY.md` and `docs\security_audit.md` for security guidance.

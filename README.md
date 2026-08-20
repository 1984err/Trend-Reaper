# Trend Reaper

Trend Reaper is a local, mechanical crypto-market research and paper-simulation
system. It collects point-in-time market extremes, measures what happened next,
searches for repeatable continuation and reversal subpatterns, and forward-tests
locked candidates. It does not place live orders.

> Observe first. Reap later.

## Research thesis

The current thesis is that assets already experiencing an extreme
cross-sectional move may show measurable continuation or reversal behavior.
Trend Reaper matches CoinGecko markets with Hyperliquid's primary perpetual
universe and catalogs the top and bottom 50 assets without requiring a fixed
move or volume threshold.

Four directions are researched independently:

- Winner continuation long
- Winner reversal short
- Loser rebound long
- Loser continuation short

The broad catalog remains unchanged while the research layer searches for
stronger subgroups. A weak parent strategy does not disqualify a stable subgroup.

## Core workflow

```text
Broad collection
    → Challenger Funnel
    → Test in Simulator
    → Robustness Gate
    → Freeze exact candidate
    → Monitor new prospective trades
    → Validate, reject, or detect degradation
```

### Broad collection

- Stores hourly snapshots in local SQLite.
- Labels forward returns after 1h, 4h, 8h, 24h, 72h, and 7 days.
- Records rank, move intensity, CoinGecko volume, Hyperliquid volume, funding,
  open interest where available, and BTC regime context.
- Records S&P 500, VIX, and US 10-year-yield context for later analysis.
- Keeps reconstructed historical data separate from prospective observations.

### Challenger Funnel

The Research page opens on a controlled subgroup search. It evaluates only
one- and two-condition entry combinations so increasingly specific filters
cannot automatically win through brute-force fitting.

The funnel uses direction-adjusted 24h and 72h returns rather than assuming a
fixed target or stop. Its chronological split is:

- 60% discovery
- 20% candidate selection
- 20% final holdout

The final holdout is displayed but cannot affect ranking or challenger status.
A challenger requires at least 40 discovery signals, 15 selection signals,
eight assets, no asset above 20% of discovery, two of three positive discovery
periods, positive discovery returns at 24h and 72h, positive selection returns,
and improvement over its parent strategy.

Selecting **Test in Simulator** transfers the exact entry filters. It does not
freeze, alert, validate, or place a trade.

### Simulator and Robustness Gate

The Simulator searches rank, move intensity, target, stop, and holding time.
The older evidence selects a configuration; newer evidence is reported
separately. Target/stop combinations that rarely exercise either boundary are
rejected.

The Robustness Gate checks:

- Positive chronological periods
- Positive neighboring exit settings
- Positive later validation
- Target and stop boundary support
- Drawdown
- Asset concentration, capped at 15% of the training sample

The displayed overall win rate is descriptive. A setup cannot be frozen unless
the gate reports **Stable enough to freeze**.

### Frozen Candidate Monitor

Freezing creates a locked custom research preset containing the exact entry and
exit rules, position size, timestamp, catalog count, and robustness result. It
does not change collection, the Challenger Funnel, the optimizer, or alerts.

Overview then evaluates only continuous signals occurring after the freeze
timestamp. Candidate states are:

- **Collecting:** insufficient new trades
- **Promising:** early positive results below the decision sample
- **Validated:** passed the predefined prospective gates
- **Rejected:** reached the decision sample and failed
- **Degrading:** recent unseen results weakened after earlier strength

The decision sample is 30 unseen trades. Validation also requires positive
average return, profit factor of at least 1.20, and drawdown no greater than
half of one configured trade amount. Frozen candidates can be deleted from
Overview without deleting market data or research results.

## Dashboard

The four primary pages are:

- **Overview:** collection health, model evidence, frozen candidates, current
  market extremes, forward outcomes, paper ledger, and regime context
- **Research:** Challenger Funnel, manual pattern explorer, current-setup
  comparison, and separate historical reconstruction
- **Simulator & Alerts:** exact entry filters, exit simulation, robustness
  checks, trade ledger, candidate freezing, and saved Telegram rules
- **Hermes Analyst:** manually triggered, read-only analysis of a compact local
  evidence packet

Dashboard summary cards:

- **Matched Markets:** CoinGecko assets also tradable on Hyperliquid
- **Valid Snapshots:** completed prospective market observations
- **Labelled Outcomes:** snapshots old enough to measure a forward result
- **Paper Positions:** simulated positions using no real money

## Requirements

- Windows 10 or 11
- Python 3.11 or newer
- Node.js 22.13 or newer
- A free CoinGecko Demo API key
- Internet access for market-data feeds
- Optional: Telegram bot and Hermes installation

## First-time setup

1. Download or clone the repository.
2. Double-click `SETUP TREND REAPER.cmd`.
3. Wait for Python and dashboard dependencies to install.
4. Copy `.env.example` to `.env.local` if setup has not already created it.
5. Put the CoinGecko Demo API key after `COINGECKO_API_KEY=` in `.env.local`.

Setup creates a private `.venv` inside the project. Git ignores `.venv` and
`.env.local`.

## Automated collection

Double-click `INSTALL HOURLY COLLECTION.cmd` once. It registers the limited-
privilege Windows task `Trend Reaper Hourly Market Snapshot`. The task runs at
the next full hour and hourly afterward without Codex or AI-token usage.

The computer must be on and the Windows account signed in. Windows can run a
missed task when the machine becomes available, but an exact missed historical
snapshot cannot be recreated.

## Open the dashboard

Double-click `OPEN TREND REAPER DASHBOARD.cmd`.

The dashboard opens at `http://127.0.0.1:3010/`. The local rule/analyst helper
uses `127.0.0.1:3011`. Both bind only to this computer.

## Optional Telegram alerts

1. Create one Telegram bot with the official BotFather.
2. Send `/start` to the bot from the private chat that should receive alerts.
3. Double-click `SETUP TELEGRAM ALERTS.cmd` and follow the prompts.

The bot token and chat ID are stored only in ignored `.env.local`. Telegram
request failures are sanitized so token-bearing request URLs are not written to
logs or tracebacks.

The Simulator can save its current exact filters as an alert rule. Double-click
`INSTALL FAST TELEGRAM ALERTS.cmd` once to register the low-priority 15-minute
scanner. It evaluates only saved rules; it has no hidden fallback strategy and
does not write 15-minute observations into the hourly research catalog. Matches
are deduplicated for 24 hours.

Useful optional settings in `.env.local`:

```text
TELEGRAM_ALERT_STRATEGIES=winner_reversal_short
TELEGRAM_HOURLY_SETUP_ALERTS=false
TELEGRAM_TRADE_CLOSURE_ALERTS=false
```

Targets, stops, holding time, and amount in an alert are a paper plan only.
Trend Reaper cannot execute the trade.

## Optional Hermes analyst

Hermes runs only when **Run Hermes analysis** is selected. It receives a compact
summary rather than the database, runs in safe/read-only mode, saves its report
locally, and cannot alter rules, alerts, files, or positions. No scheduled
Hermes task is installed by Trend Reaper.

## Historical reconstruction

Historical reconstruction accelerates hypothesis research but never becomes
prospective evidence:

```powershell
.\.venv\Scripts\python.exe tools\backfill_current_rules.py --days 60 --universe-limit 100
.\.venv\Scripts\python.exe tools\export_dashboard.py
```

It reconstructs the currently matched universe, so delisted or no-longer-
matched markets may be absent. The dashboard labels these rows as backfill.

## Baseline experiment

The original paper probe remains a labeled baseline rather than a catalog
admission rule. It uses top-20 rank, an 8% move, $10 million CoinGecko volume,
$1 million Hyperliquid volume, a 5% target, 8% stop, 72-hour timeout, $100
synthetic notional, and 5 basis points per side. Research and the Challenger
Funnel are not restricted to these parameters.

## Manual verification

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

## Local files

- Research database: `data\collector\extremes.db`
- Scheduler logs: `data\collector\logs`
- Saved alert rules: `data\alert-rules.json`
- Hermes report: `data\hermes-research\latest.json`
- Dashboard summary: `dashboard\public\data\dashboard.json`
- Scenario paths: `dashboard\public\data\scenarios.json`

The database, credentials, alert rules, logs, virtual environment, and private
reports are excluded from the GitHub package. A normal clone starts a new local
prospective database. Copy `extremes.db` separately and privately if historical
continuity between your own machines is required.

## Publishing safely

From the private working project, run:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools\build_github_package.ps1
```

Push only this generated folder:

```text
github-package\trend-reaper
```

Do not initialize or publish the outer working folder. The allowlisted package
excludes `.env.local`, Telegram information, API keys, databases, logs,
spreadsheets, caches, generated builds, and private analysis. Review
`github-package\SECURITY-REPORT.txt` and `git status` before committing.

See `SECURITY.md` and `docs\security_audit.md` for additional guidance.

## Scope and risk

Trend Reaper is research software, not financial advice. Backtests, reconstructed
history, simulated trades, and model scores can fail in live markets. Live
execution should not be added without a separate security and risk review.

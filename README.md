# Trend Reaper

Trend Reaper is a local, read-only crypto major-trend research system. It studies
the cross-sectional behavior of CoinGecko-ranked assets matched to Binance and
Hyperliquid data. Its active state engine separates seven-day structural trend,
24-hour market phase, one-hour impulse, and cross-source confirmation. Legacy
expansion/cooling labels remain preserved for research but have no directional authority.

It does not place trades. Historical paper-trading records remain in the local
database for preservation, but trade simulation is not part of the active app.

## Active workflow

1. CoinGecko defines a stable point-in-time risk-sensitive top-200 universe.
2. Binance and Hyperliquid enrich that universe without deciding which assets count.
3. The market engine calculates 1h, 24h, and 7d breadth, median returns, relative
   volume, breadth acceleration, concentration, leadership, migration, OI changes,
   funding, premium, BTC context, and regime changes.
4. Hourly-downsampled slopes, horizon interactions, winner/loser migration,
   top-50 propagation, volume/OI confirmation, macro conditioning, and
   false-discovery-controlled asset leadership feed the research engine.
5. The dashboard refreshes automatically and exposes the exact formulas,
   counts, confirmation failures, and withheld directional claims.
6. Historical reconstruction proposes hypotheses; non-overlapping prospective outcomes decide
   whether those hypotheses become reliable.
7. Hermes may be run manually for a cached, read-only adversarial quant review. It is never
   called by the collector or dashboard refresh loop.

## Research Charter

`docs/research_charter.md` is the versioned source of truth for the study's
mission, evidence hierarchy, success and failure standards, non-goals, and
Hermes authority. Every manual Hermes review receives a compact primer from
that charter. Editing the charter changes its fingerprint and invalidates the
old Hermes cache, so a review cannot silently use outdated instructions.

The full charter remains local and auditable. Only its compact primer, version,
and fingerprint are added to a Hermes evidence packet, keeping usage small.

## Research memory

Hermes reviews are stored locally with structured recommendations. Each
recommendation has an hypothesis, controlled test, falsifier, optional linked
candidate, user decision, and later outcome. Accepted recommendations linked to
a deterministic candidate are updated by the normal collector without AI.
Supported or rejected tests become durable lessons; failed ideas are not erased.

The Analyst page displays **Review worthwhile** only when at least one bounded
milestone occurs: seven days elapsed, five new outcomes matured, the regime
changed, or research blockers changed. Pressing review with unchanged evidence
returns the cache rather than making another Hermes call.

## Dashboard pages

- **Market Status:** structural trend, intermediate phase, immediate impulse,
  cross-market confirmation, breadth counts, slopes, participation, and explicit
  separation between market description and unsupported prediction.
- **Research Status:** historical versus prospective evidence and a visible
  explanation whenever research reliability is not improving, benchmark comparisons,
  and a controlled pattern funnel with untouched chronological holdouts.
- **Asset Behavior:** leaders, laggards, cooling assets, and contributors to the
  aggregate market reading. This is descriptive, not a trade list.
- **Hermes Analyst:** optional adversarial review of the thesis, formulas, labels,
  study quality, unused data, logical validity, statistical integrity, failures,
  and the next controlled research tests. Hermes
  does not produce market calls or modify the system.

## Setup on a new Windows machine

1. Install Python 3.11+ and Node.js 22+.
2. Clone this repository.
3. Double-click `SETUP TREND REAPER.cmd`.
4. Put required local API settings in `.env`; never commit that file.
5. Double-click `INSTALL MARKET INTERNALS.cmd` to install the hidden 15-minute
   Windows collection task.
6. Double-click `OPEN TREND REAPER DASHBOARD.cmd` whenever you want the UI.

The collector runs without Codex, Hermes, or AI-token usage. The dashboard binds
to loopback only (`127.0.0.1`) and is not exposed to the local network.

## Update cadence

- Windows collection task: every 15 minutes, hidden and below-normal priority.
- Dashboard data check: every 30 seconds; this only reads the latest local JSON.
- Hermes: manual button only and unchanged evidence is served from cache.

CoinGecko limits may affect the practical update speed. A failed run does not
overwrite the last valid dashboard state.

## Data and research integrity

- Local database: `data/collector/extremes.db`
- Dashboard export: `dashboard/public/data/dashboard.json`
- Multi-source study: `outputs/research/top300_multisource/`
- Portable historical feature reconstruction: `data/research/major_trend_historical_features.json`
- Hermes cache: `data/hermes-research/latest.json`
- Research Charter: `docs/research_charter.md`

Historical reconstruction and clean prospective data are shown separately.
Adjacent snapshots are not treated as independent events. Changing universe
coverage, missing volume baselines, regime imbalance, and small samples are
surfaced as research blockers rather than hidden.

The hierarchical state engine uses hourly-downsampled observations for slopes.
Composite 24-hour outcome episodes cannot overlap. Per-asset leadership scans
apply Benjamini-Hochberg false-discovery control before any apparent leader is
treated as more than a discovery candidate. A contradicted legacy claim may be
suspended from operational interpretation without deleting its original record.

Internet or provider outages are preserved as explicit collection gaps. Trend
Reaper never fabricates point-in-time snapshots for a missing interval. Outcome
windows that cannot be observed are marked censored instead of remaining
pending or being counted as wins/losses. Time-based 6-hour comparisons require
an actual observation near six hours earlier, and clean-history duration is
based on observed hourly coverage rather than elapsed calendar time.

The learned 12h/24h/48h outlook is withheld unless it beats simple majority,
BTC-momentum, and raw-breadth benchmarks. Candidate thresholds are limited to
predeclared discovery quantiles; validation and holdout periods cannot choose
the threshold. Every promoted candidate is then tracked on clean prospective
episodes until it is supported or rejected.

The Research page also maintains three controlled tests: neighboring 12-hour
move-concentration thresholds are evaluated as one stability family, the full
model is compared with a frozen BTC/breadth/concentration model on completed
forward folds, and cross-source relative volume remains dormant until all three
source baselines are usable. These tests use non-overlapping outcomes rather
than treating adjacent snapshots as independent evidence.

Weighted and source-volume metrics are additionally protected by a versioned
integrity contract. New snapshots preserve point-in-time membership, eligible
denominators, source observation times, coverage, and the missing-value policy.
The system independently recomputes the metrics at hourly boundaries and keeps
volume-derived research quarantined until 20 consecutive audited boundaries
match within 0.1 percentage point. Missing sources remain null, never zero.

## Development checks

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m pytest
Set-Location dashboard
npm test
```

Secrets, local databases, logs, generated caches, and environment files must
remain excluded by `.gitignore`.

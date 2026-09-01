# Trend Reaper

Trend Reaper is a local, read-only crypto research system for studying turning
points at the extremes of ranked gainers and losers lists. It collects
point-in-time CoinGecko market data, enriches it with available Binance and
Hyperliquid context, preserves the outcome history in SQLite, and presents the
study through a local dashboard.

It does not place trades. Old paper-trading and superseded research records may
remain in the local database for preservation, but they are not active evidence.

## Active research question

The primary question is: **what changes before a token at the losers extreme
leaves that extreme, and which changes distinguish a genuine reversal from a
temporary pause?**

Each successful prospective run:

1. Selects the point-in-time CoinGecko top 300 by market capitalization.
2. Retains assets with a reported price, rank, and at least $50,000 of 24-hour volume.
3. Keeps 24-hour and 7-day returns as separate studies.
4. Labels the 30 highest returns as winners and the 30 lowest as losers for each horizon.
   Return ties use CoinGecko's original provider market-cap rank, then CoinGecko id.
5. Keeps every other eligible token as middle/background rather than calling it a winner or loser.
6. Opens an origin episode when a token appears in a ranked extreme.
7. Starts a turning-point attempt when the token first leaves that extreme.
8. Confirms the reversal only if the token later reaches the opposite top/bottom-30 list.
9. Records a relapse if it returns to the origin extreme first.
10. Keeps unresolved attempts pending and censors outages, missing data, and universe exits.

Loser-origin reversal is the primary channel. Winner-origin reversal is the
required symmetric channel for studying pump exhaustion and, later, aggregate
transition pressure.

The full machine-readable definition is in
`docs/token_transition_contract.json`; the research standard and Hermes primer
are in `docs/research_charter.md`.

## Current build boundary

Active now:

- Point-in-time top-300 membership with a $50,000 volume floor.
- Fixed top/bottom-30 membership for 24h and 7d.
- Durable origin episodes, extreme-list exits, confirmations, relapses, pending attempts, and censoring.
- Descriptive broad-market context and asset behavior pages.
- Manual, cached Hermes review of the research design.
- A declared source-field contract covering CoinGecko, Binance, and Hyperliquid.
- Per-run source health, venue-match coverage, and field-level non-null coverage.
- A joined feature ledger that makes preserved source measurements available to the later exit-anchored study without making them active evidence early.
- Deterministic ranked-membership replay with tail-cutoff audit rows.
- Immutable candidate-time risk sets frozen from the final pre-exit observation.
- A prospective universe-derivation ledger recording every received CoinGecko row, ordered gate results, exclusion reason, and final eligible ordinal.
- Explicit rank lineage separating CoinGecko provider rank from the post-filter eligible ordinal across observations, attempts, controls, and replay audits.
- A frozen independent-maturity gate that separates observations, episodes, attempts, controls, and control rows; compares attempt-, episode-, and six-hour market-block-balanced outcomes; and keeps inference disabled until all four strata are independently mature.
- A leakage-safe candidate-time feature surface retaining every case and control before exit, with explicit null handling and case/control plus market-cap-stratified venue-coverage audits.
- Audited 1h, 6h, 24h, and 72h pre-exit paths that remain inside the same exposure episode, require observed origin-extreme membership, and preserve unavailable-history reasons without imputation.
- Optional Telegram notice when the dashboard's exact Primary Structure value changes.

Not active yet:

- Pre-exit feature selection.
- Controlled precursor-pattern discovery.
- Candidate validation.
- Operational broad-market interpretation from token turning points.

Those later stages must be rebuilt around the corrected extreme-list exit
time. The previous feature/discovery pipeline cannot be reused because it was
anchored to zero-sign crossings.

The current maturity gate requires each 24h/7d × loser/winner-origin stratum to
contain at least 20 unique confirmed episode clusters, 20 unique relapsed
episode clusters, and 20 conservative independent clusters. Passing the gate
permits controlled feature analysis; it does not validate the thesis.

The pre-exit dataset is now structurally ready. The appropriate next action is
to collect additional independent market-time blocks and 7d confirmations—not
to weaken the gate or begin outcome-driven feature searching early.

## Archived study

The superseded `token-transition-v1.1` study classified every positive-return
token as a winner and every negative-return token as a loser inside a filtered
top-200 universe. It therefore measured sign crossings, not the end of an
extreme pump or drop.

Its source, database rows, candidates, validation results, and Hermes memory
are preserved read-only in `docs/legacy_research_archive.json`. The live
collector, dashboard interpretation, and Hermes evidence packet exclude them.
Old top-200 rows are never relabeled as historical top-300 extremes.

## Dashboard pages

- **Market Status:** live descriptive participation and broad-market context.
- **Research Status:** exact list definitions, current extreme counts, turning-point outcomes, blockers, and archive boundary.
- **Asset Behavior:** descriptive asset-level behavior; not a trade list.
- **Hermes Analyst:** optional adversarial audit of the study, definitions, data integrity, and next controlled tests.

## Setup on a Windows machine

1. Install Python 3.11+ and Node.js 22+.
2. Clone this repository.
3. Double-click `SETUP TREND REAPER.cmd`.
4. Put local API settings in `.env`; never commit that file.
5. Double-click `INSTALL MARKET INTERNALS.cmd` to install the hidden 15-minute collection task.
6. Double-click `OPEN TREND REAPER DASHBOARD.cmd` to open the local UI.

The collector runs without Codex, Hermes, or AI-token usage. The dashboard
binds to `127.0.0.1`, so it is not exposed to the local network.

## Cadence and storage

- Collection task: every 15 minutes, hidden and below-normal priority.
- Dashboard refresh: every 30 seconds from local JSON.
- Hermes: manual only; unchanged evidence is served from cache.
- SQLite database: `data/collector/extremes.db`.
- Dashboard export: `dashboard/public/data/dashboard.json`.
- Hermes cache: `data/hermes-research/latest.json`.

Active tables:

- `internals_runs`
- `internals_assets`
- `source_field_coverage`
- `extreme_research_contracts`
- `extreme_state_runs`
- `extreme_state_observations`
- `extreme_origin_episodes`
- `extreme_turning_attempts`
- `primary_structure_alert_state`
- `primary_structure_alert_events`
- `universe_derivation_contracts`
- `universe_derivation_runs`
- `universe_derivation_rows`

The `extreme_feature_ledger` view joins each ranked membership observation to
the source measurements that existed at that exact run. The Research Status
page distinguishes fields used for list construction from fields merely
preserved for future precursor testing. An asset missing Binance or
Hyperliquid coverage remains missing; it is never converted to a zero.

Local databases, logs, generated caches, environment files, and credentials
are excluded by `.gitignore`.

## Research integrity

- Winner and loser are fixed ranked-tail memberships, not positive/negative signs.
- Ties resolve deterministically by return, market-cap universe rank, then CoinGecko id.
- 24h and 7d outcomes are never pooled.
- A list exit is a candidate turning point, not a confirmed reversal.
- Pending attempts are not counted as failures.
- A direct origin-tail to opposite-tail jump confirms immediately at the exit observation; middle exits require a later confirmation.
- Repeated attempts after relapse are nested dependent observations, not independent episodes.
- Provider gaps and missing observations never create inferred events.
- Adjacent 15-minute snapshots are correlated measurements, not independent evidence.
- Changed list sizes, universes, labels, or outcomes require a new contract version.
- No token-level result becomes a broad-market claim without incremental benchmark testing.

## Development checks

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
Set-Location dashboard
npm test
npm run build
```

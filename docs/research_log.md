# Trend Reaper Research Log

## 2026-09-01 — Fixed pre-exit paths activated

- Froze `extreme-pre-exit-path-v1` at 1h, 6h, 24h, and 72h before candidate exit with a 22.5-minute matching tolerance.
- Every match must precede exit, remain inside the same exposure episode, and show the token still occupying its origin extreme. Paths never borrow history across an episode boundary.
- Backfilled 150,120 paths over 1,251 attempts and their 37,530 frozen case/control rows. The audit found zero timing, tolerance, episode, membership, reference, count, missing-reason, or outcome-column violations.
- Current matched coverage is 77.8% at 1h and 14.3% at 6h. No 24h or 72h paths are yet available because the active exposure episodes and clean prospective history are still too young. Of 115,562 unavailable paths, 114,629 correctly predate their episode start and 933 find the token outside its origin extreme at the requested lag.
- One-hour availability is lower for cases than controls (61.7% versus 78.3%), proving episode-age/history availability must be handled explicitly in later comparisons.
- No confirmed-versus-relapsed comparison or feature selection was enabled. With the pre-exit structure complete, development should stop while independent market blocks and 7d confirmations accumulate.

## 2026-09-01 — Candidate-time feature readiness activated

- Froze `extreme-candidate-feature-readiness-v1` as an availability and selection-bias audit; feature scoring and outcome comparison remain disabled.
- Created a pre-exit feature surface for every immutable case and control using the final same-horizon origin-tail snapshot before candidate exit. No attempt status, outcome, confirmation time, or post-exit field is exposed.
- At run 878, all 37,320 frozen risk-set rows appeared in the feature surface: 1,244 cases, 36,076 controls, zero dropped rows, and zero missing anchor-source rows.
- Binance and Hyperliquid absence remains null with explicit matching provenance. Venue availability never filters the CoinGecko case/control population.
- The live audit already demonstrates why this matters: venue coverage differs by up to roughly 7.3 percentage points between cases and controls within a stratum and by more than 50 percentage points between top-50 and rank-51-plus assets in some strata. Later models must condition on this availability structure rather than treating missing venue data as zero or as random.
- The Research dashboard now exposes venue coverage by horizon, origin side, case/control status, and market-cap stratum. This phase makes no precursor or market claim.

## 2026-09-01 — Independent maturity and denominator gate activated

- Froze `extreme-inference-maturity-v1` without changing any universe, list, exit, confirmation, relapse, or censoring outcome.
- Observations, origin episodes, turning attempts, frozen risk sets, and risk-set rows now have visibly separate counters and denominators. Episode and attempt censor reasons are no longer presented as interchangeable totals.
- Every 24h/7d × loser/winner-origin stratum is compared under raw attempt weighting, equal-weighted exposure episodes, and equal-weighted six-hour exit-time blocks.
- Inference remains disabled until each stratum has 20 unique confirmed episode clusters, 20 unique relapsed episode clusters, 20 conservative independent clusters, and the same descriptive majority under all three weighting methods.
- At run 876, all four strata remained `collecting`. The 24h strata had enough confirmed and relapsed episode clusters but only 10 independent six-hour blocks. The 7d loser and winner strata had only 2 and 1 confirmed episode clusters, respectively, and 10 and 9 conservative independent clusters.
- Pending and censored attempts remain explicit competing states but are excluded from mature confirmation-rate denominators. This phase enables no pattern, precursor, or market claim.

## 2026-09-01 — Rank lineage clarified and replayed

- Froze `extreme-rank-lineage-v1` without changing the active universe, tail size, event, or outcome definitions.
- CoinGecko provider market-cap rank is now named separately from the post-filter eligible ordinal in observations, turning attempts, frozen risk sets, audits, documentation, and the dashboard.
- Return ties now explicitly use provider market-cap rank and then CoinGecko id. Eligible ordinal is lineage/display only; the legacy `universe_rank` field remains a compatible alias for it.
- Backfilled both explicit rank fields from stored point-in-time observations rather than reconstructing them.
- Replayed all 199 active runs and 106,276 memberships under the clarified tie key. Existing memberships and outcomes produced zero mismatches, and all 1,226 attempt risk sets retained exact rank lineage.

## 2026-09-01 — Universe derivation ledger activated

- Added prospective `universe-derivation-v1` storage without changing the active top-300 or volume-floor rules.
- Every CoinGecko row received by a new run now retains its source position, provider market-cap rank, price and volume availability, top-300 result, volume-floor result, 24h/7d return availability, final eligibility, exclusion reason, and eligible ordinal.
- Gate order is frozen as provider rank validity, top-300 membership, price availability, volume availability, then the $50,000 volume floor.
- The derivation and eligible research universe are written inside the same SQLite transaction. Their eligible counts must agree or the run fails closed.
- Earlier runs remain honestly marked by absence of a derivation record; excluded historical rows are not reconstructed from incomplete data.

## 2026-08-31 — Ranked-extreme ledger replay and immutable controls

Installed deterministic per-run replay of the active top/bottom-30 membership
rules, including cutoff rows at positions 29–31 for each tail and horizon.
Every turning attempt now freezes its case and same-horizon origin-tail controls
from the final observation strictly before exit. Direct tail-to-tail jumps are
explicitly immediate confirmations; middle exits cannot confirm on their exit
observation. Repeated post-relapse attempts remain nested within an exposure
episode and are recorded as dependent evidence.

The initial audit replayed 36 active runs and 19,132 horizon memberships,
materialized risk sets for all 230 attempts, and found zero membership, cutoff,
direct-jump, timing, gap, case-count, or risk-row violations. Thirteen older
combined censor reasons were deterministically reconciled to universe exits
from their stored end-run observations. Provider gaps, missing returns, and
universe exits are distinct for all new censoring.

The dashboard collection-coverage denominator was corrected and can no longer
exceed 100%. Positive/negative sign breadth is now explicitly named context and
is not presented as ranked winner/loser membership. Hermes receives the compact
replay audit, boundary rows, control coverage, censor reconciliation, and the
frozen direct-jump/dependence policies.

## 2026-08-30 — Source-accountability and preservation contract

Audited the active collector against the measurements returned by CoinGecko,
Binance, and Hyperliquid. Added a 30-field declared source contract, preserved
high/low/range, spot participation, bid/ask, perpetual price, open-interest,
funding, and premium inputs, and recorded field-level coverage for every new
run. Source request failure is now distinct from an asset that is simply not
listed or safely matched on Binance or Hyperliquid.

Added `extreme_feature_ledger`, a point-in-time join from every active ranked
membership observation to its preserved source measurements. These fields are
available to the future exit-anchored feature phase but remain unable to affect
current conclusions. Removed legacy positive/negative sign-crossing migration
shares from new active summaries and from descriptive condition formulas.
Historical rows and archived research were retained unchanged.

## 2026-08-30 — Ranked-extreme contract correction

Archived the active sign-column study after confirming it answered the wrong
question: every positive return was treated as a winner and every negative
return as a loser. Installed `extreme-turning-point-v1` with a point-in-time
CoinGecko top-300 market-cap population, a $50,000 24-hour volume floor, and
fixed top/bottom-30 tails for separate 24h and 7d horizons.

The first clean run retained 264 eligible assets and exactly 30 members in each
tail. It opened 120 origin episodes. The active event ledger now treats exit
from an origin extreme as a candidate, opposite-tail entry as confirmation,
and origin-tail re-entry as relapse. The earlier feature, discovery and
validation rows remain preserved but are excluded from active computation,
dashboard interpretation and Hermes evidence.

## 2026-08-30 — Phase 6 live-learning bridge

Upgraded controlled discovery to `transition-discovery-v2`. The previous build
correctly protected new data but created a deadlock: Phase 6 could not increase
its evidence, while Phase 7 could not open until Phase 6 produced a candidate.
The complete version-1 contract, 256 candidate rows and score count were copied
into `transition_discovery_archives` before the active tables were rebuilt.

The historical 60/20/20 folds remain unchanged and the historical holdout stays
unscored. Prospective six-hour blocks before candidate freeze now receive a
fixed, value-blind discovery, discovery, selection assignment. This sequence is
determined by time relative to the prospective boundary and cannot change after
feature values or outcomes are examined. A candidate that freezes immediately
stops receiving later Phase 6 rows; those later events belong exclusively to
its Phase 7 forward cohort.

The first version-2 build stored 21,342 discovery/selection comparisons, of
which 426 came from pre-freeze live evidence. It passed all score-count,
percentile, mechanical-lag and post-freeze leakage checks. No candidate froze.
The leading diagnostic now clears the exploratory discovery q ceiling but still
has only two of the required three independent selection blocks. The collector
will rebuild Phase 6 once per new six-hour block to advance the study without
adding a heavy computation to every 15-minute collection.

## 2026-08-30 — Phase 7 sealed candidate validation

Installed `transition-validation-v1` as the mandatory boundary between bounded
discovery and any claim of validated transition evidence. A Phase 6 candidate
must first qualify unchanged; Phase 7 then stores an exact fingerprint of its
horizon, direction, lag, feature and discovery/selection evidence. Only after
that freeze may the candidate's final chronological historical fold be scored.
Its forward cohort accepts only prospective events observed strictly after the
freeze timestamp.

Historical and forward cohorts must each contain at least 30 scored events in
six independent six-hour blocks, preserve a minimum two-percentage-point effect
in the frozen direction, clear Bonferroni-adjusted significance, cover at least
60% of eligible events, keep every asset below 15% of cases, and show the same
direction in adequately sampled top-50 and rank-51–200 strata. Both cohorts
must pass; one cannot compensate for failure in the other.

The initial installation found zero eligible Phase 6 candidates. The gate is
therefore `sealed_waiting_for_phase6`, with zero frozen candidates, zero
historical-holdout scores and zero prospective validation scores. This is the
intended research result: the validation machinery exists, while untouched
evidence remains genuinely untouched.

## 2026-08-30 — Phase 6 controlled precursor discovery

Installed `transition-discovery-v1` as a bounded case-versus-risk-set search.
Sixteen frozen feature definitions are evaluated separately at eligible 1h, 6h,
24h and 72h paths for each 24h/7d loser→winner and winner→loser channel. A case
is percentile-ranked only against unresolved episodes eligible for the same
transition at that lag-aligned timestamp. The 15-minute mechanical boundary is
excluded from candidate selection.

Adjacent events are reduced to equal-weighted six-hour event-time blocks.
Discovery inference uses exact block sign-flip tests for the current small block
count, followed by Benjamini–Hochberg correction within each horizon/direction.
Candidates also require minimum event coverage, discovery and later-selection
effect sizes, three later-fold blocks, and no single asset above 15% of usable
cases. The last chronological 20% stores counts only; its feature scores and all
prospective event scores remain uncalculated and sealed for Phase 7.

The initial run created 256 bounded tests and 20,916 auditable discovery/selection
event scores. It produced zero provisional candidates: 240 candidate channels
are underpowered and 16 are explicit distance-to-boundary benchmarks. The
strongest current diagnostic is lower episode duration one hour before a 7d
loser→winner crossing (−30.2 percentile points in discovery and −27.3 in
selection), but it has only two independent selection blocks and a corrected
q-value of 0.109. It is therefore not a pattern finding. Thresholds and the
sealed evidence were preserved instead of being weakened to manufacture one.

## 2026-08-30 — Phase 5 pre-event feature and risk-set dataset

Installed `transition-features-v1` over the frozen Phase 4 event registry. Each
token/horizon observation now preserves the source metrics, literal state,
episode exposure, rank, cross-source volume and available derivatives context
that existed at that timestamp. Event paths are attached at fixed 15-minute,
1-hour, 6-hour, 24-hour and 72-hour lags without using later observations or
crossing episode boundaries.

The 15-minute path is explicitly tagged as a mechanical boundary benchmark and
barred from later candidate selection. For 24h and 7d rolling changes, the
dataset separately measures the move entering the window and the old move
expiring from it so a mechanical roll-off is not mistaken for fresh reversal
pressure. Every event also receives a same-time, same-horizon, same-direction
risk set containing exactly one event case and all eligible unresolved episodes.

The production migration covered all 293 registered runs and created 117,200
feature observations, 17,795 fixed-lag paths for 3,559 literal events, and
361,934 matched risk-set rows. Available paths currently number 3,103 at 15m,
1,793 at 1h, 660 at 6h, 247 at 24h and zero at 72h; the missing long lags reflect
the limited continuous source-history span and are not imputed. The full audit
found zero lookahead violations, episode mismatches, mechanical-benchmark errors,
case-count errors or risk-set mismatches.

These counts describe an analysis-ready dataset, not independent samples or a
predictive finding. Phase 6 must define bounded feature families, control
multiple testing and validate chronologically before any precursor claim.

## 2026-08-30 — Phase 4 literal transition-event registry

Installed `token-transition-events-v1` over the immutable Phase 3 ledger. The
registry maintains separate 24h and 7d loser→winner and winner→loser episodes.
An event completes only at the first observed opposite-column state. Unchanged
observations preserve an open episode; missing values, universe exits, provider
gaps and the historical/prospective boundary censor it.

Historical reconstruction produced 3,515 literal events across 289 historical state runs:
1,480 24h loser→winner, 1,499 24h winner→loser, 235 7d loser→winner and 301 7d
winner→loser. These are correlated raw labels used to build the next research
dataset—not independent samples, predictive findings or evidence of edge. The
first prospective run correctly started new episodes across the frozen evidence
boundary and produced no inherited historical-to-prospective event.

Every future source snapshot, state observation, episode update and event now
commits atomically. Phase 5 must attach lagged features, rolling-window controls
and same-time unresolved risk sets before any precursor-pattern analysis.

## 2026-08-30 — Phase 3 persistent token-state history

Installed `token-state-history-v1` as a transactional ledger beside the
point-in-time market internals. Every eligible asset now receives one 24h and
one 7d observation per successful source run with its literal column state,
source change, rank, prior observed state, state entry, observed snapshot count,
observed exposure, calendar duration, gap length and continuity status.

Missing metric values, universe exits, provider gaps longer than 22.5 minutes
and the historical/prospective contract boundary censor prior valid states.
Unobserved time is never counted as exposure. A state-ledger failure rolls back
the source internals run in the same database transaction.

Existing `market-internals-v3` rows were reconstructed as historical evidence:
289 source runs produced 115,600 horizon-state observations. The frozen clean
prospective boundary begins with internals run 656. Historical reconstruction
cannot be silently promoted into prospective transition evidence.

Phase 3 intentionally created no transition-event or pattern-outcome table.
That boundary prevented a raw sign change from being mistaken for a registered
event before the Phase 4 episode rules were implemented.

## 2026-08-30 — Phase 2 legacy research archive

All research whose outcome was future BTC direction or return is suspended from
the live research path and preserved under
`docs/legacy_research_archive.json`. This includes the 12h/24h/48h BTC outlook,
BTC-return candidate funnel, regime-to-BTC hypotheses, asset-leads-BTC scan and
Hermes memory created under those contracts.

The live dashboard export no longer computes those models. The active Research
page shows only the token-transition contract, collection readiness, active
phase dependencies and a read-only archive manifest. Hermes receives the active
contract and collection-integrity evidence, not legacy outcomes or conclusions.

Existing source modules, market data, prior reports, recommendations and lessons
were not deleted. Research-memory rows are contract-versioned: legacy rows are
counted as archived and excluded from the active recommendation lifecycle.

## 2026-08-30 — Historical token-transition contract v1.1 (superseded)

This entry records the frozen definition used by the archived sign-column
study. It is not the active contract. The later ranked-extreme correction is
versioned separately as `extreme-turning-point-v1` and begins from its own
prospective boundary.

The active primary event is now an individual token observed in a 24h or 7d
loser column later first appearing in the corresponding winner column. The two
horizons are separate studies. Fixed price targets, trade outcomes, BTC/ETH
returns and discretionary rebound definitions are prohibited substitutes.

Winner-to-loser is a required parallel deterioration channel, while
loser-to-winner remains the primary discovery thesis. State duration, state
history, unresolved exposure and censoring are required infrastructure for
both directions. Unresolved observations are comparison risk sets, not a
continuation strategy or failed transition.

The broader-market claim is explicitly downstream and unproven: only after
token-level pre-transition patterns survive validation may their aggregate
prevalence and market-cap propagation be tested against raw breadth, BTC, ETH
and a simple equal-weighted crypto-market measure.

The exact frozen semantics are stored in
`docs/token_transition_contract.json`. Phase 1 intentionally does not select
transition-database implementation, features, prediction horizons, models,
promotion thresholds or market calls.

> Historical note: the 2026-08-07 lane/EMA experiments below predate the current
> directional winner/loser catalog, Challenger Funnel, Robustness Gate, and
> prospective Candidate Monitor. They are retained for provenance and do not
> describe the active research workflow.

## 2026-08-07 — Frozen baseline and first pattern comparison

All simulations use completed 4h candles, next-open entry, 0.5% equity risk,
0.25 ATR stop buffer, 2R target, 30-bar timeout, 4.5 bps fee and 2 bps
slippage per side. Results are exploratory and in-sample unless explicitly
identified as out-of-sample.

### Available Hyperliquid history

| Asset | First candle | Last candle | Bars |
|---|---:|---:|---:|
| BTC | 2024-05-29 | 2026-08-07 | 4,801 |
| GOLD (`xyz:GOLD`) | 2025-12-22 | 2026-08-07 | 1,369 |
| XYZ100 (`xyz:XYZ100`) | 2025-10-13 | 2026-08-07 | 1,789 |

### Frozen ETH-derived baseline

| Asset | Trades | Expectancy | Profit factor | Net P&L |
|---|---:|---:|---:|---:|
| BTC | 176 | -0.102R | 0.85 | -$895.63 |
| GOLD | 45 | +0.024R | 1.03 | +$44.23 |
| XYZ100 | 64 | -0.223R | 0.69 | -$701.53 |

Conclusion: reject the combined baseline as a universal strategy.

### Exploratory candidate comparison

- BTC long EMA reclaim: 49 trades, +0.254R expectancy, $628.06 net. It was
  positive in the first 60% but negative in the last 40%; not stable enough.
- GOLD short lane rejection: 14 trades, +0.575R expectancy, $406.55 net. Both
  chronological segments were positive, but the sample is very small and all
  history is from one recent market regime.
- XYZ100 short lane reclaim: 6 trades, +0.422R expectancy. Reject as evidence:
  one test segment contained only one losing trade.

### Current decisions

1. Do not deploy any candidate.
2. Preserve GOLD short lane rejection as a hypothesis for longer-history tests.
3. Preserve BTC long EMA reclaim as a regime-sensitive hypothesis, not a stable edge.
4. Seek longer proxy history for GOLD and Nasdaq signals, then validate execution
   separately on Hyperliquid.
5. Add explicit trend/chop and volatility-regime diagnostics before tuning exits.

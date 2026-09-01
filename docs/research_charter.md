---
title: Trend Reaper Research Charter
version: 3.4.0
status: active
---

# Mission

Discover observable changes around the end of an extreme token pump or drop.
The primary question is what distinguishes a token leaving the losers extreme
and eventually entering the winners extreme from a temporary pause that falls
back into the losers list. The symmetric winner-reversal channel is required.
Only after token-level patterns survive controlled testing may their aggregate
prevalence be tested as information about broad crypto market conditions.

# Fixed source population and lists

Each successful prospective run begins with the point-in-time CoinGecko top
300 by market capitalization. Tokens require a reported price, rank, and at
least $50,000 of 24-hour volume. No silent stablecoin, wrapped-token, or asset
class exclusion may alter this list.

Two rank fields have distinct meanings. Provider market-cap rank is the
CoinGecko `market_cap_rank` received before Trend Reaper filters. Eligible
ordinal is the one-based position after the top-300, price, and volume gates.
Winner and loser ties are resolved by horizon return, then provider market-cap
rank, then CoinGecko id. Eligible ordinal is retained for lineage and display;
it is not the tie breaker. The legacy database name `universe_rank` is an
alias for eligible ordinal only.

The 24-hour and 7-day horizons remain separate. Within each horizon, the 30
highest returns are winners, the 30 lowest returns are losers, and every other
eligible token is middle/background. Winner and loser are rank memberships,
not synonyms for positive and negative returns.

# Primary event and outcomes

The primary origin episode begins when a token is observed in a bottom-30
loser list. The first observed exit from that list is a turning-point
candidate. The attempt confirms only if the token subsequently enters the
top-30 winner list for the same horizon. Re-entry into the loser list before
confirmation is a relapse. Until either event occurs, the attempt is pending.
When adjacent observations show a direct bottom-30 to top-30 jump, the second
observation is both the first observed exit and immediate confirmation. It has
zero observed elapsed minutes and does not require an added persistence rule.
A relapse completes that attempt. If the token is again observed in its origin
extreme, a later exit may start another attempt within the same exposure
episode. Such repeated attempts are nested, dependent evidence—not additional
independent market episodes.

The winner-origin channel is symmetric and required. It measures exhaustion
after an extreme pump and later provides the opposite side of aggregate
transition pressure. It cannot replace the primary loser-origin question.

# Evidence and controls

The full eligible universe is context and the source of valid same-time
controls. At an exit time, useful comparisons include tokens still exposed in
the same origin extreme, relapsed attempts, confirmed attempts, and properly
censored attempts. Adjacent snapshots and tokens responding to the same market
shock are correlated; they are not independent evidence.

Provider gaps, missing horizon returns, and universe exits censor open episodes
and attempts under separate reasons. Trend Reaper never fabricates an unobserved list exit or opposite-tail
entry. Old top-200 rows cannot reconstruct exact historical top-300 membership,
so the corrected contract begins with a clean prospective boundary.

# Independent maturity gate

Observations, origin episodes, turning attempts, frozen risk sets, and risk-set
rows are separate entity types and may not share a denominator. Episode and
attempt censor reasons are also reported separately.

The four 24h/7d by loser/winner-origin strata must each contain at least 20
unique confirmed episode clusters, 20 unique relapsed episode clusters, and a
conservative effective count of 20. The effective count is the smaller of
unique matured exposure episodes and unique six-hour exit-time blocks. Raw
attempt weighting, equal-weighted episode clusters, and equal-weighted
market-time blocks must retain the same descriptive majority outcome. Pending
and censored attempts remain visible but are excluded from the matured outcome
rate. Until every stratum passes, statistical inference and precursor claims
remain disabled. Passing this gate permits controlled analysis; it does not
validate the thesis.

# Candidate-time feature readiness

Every frozen case and control receives a leakage-safe feature row from its last
observed same-horizon origin-tail snapshot strictly before the candidate exit.
The feature surface may contain ranks, returns, CoinGecko measurements,
Binance spot context, Hyperliquid derivatives context, source availability,
and matching provenance. It may not contain attempt status, outcome,
confirmation time, or post-exit measurements.

Missing Binance or Hyperliquid coverage never removes a token from the main
case/control population. Missing values remain null, coverage is explicit, and
missing is never zero. Coverage must be compared between cases and controls,
top-50 and rank-51-plus assets, both horizons, and both origin sides before a
venue-derived field can be tested. This phase audits availability and selection
bias only; it does not score a feature or compare outcomes.

# Fixed pre-exit paths

Every frozen case and control receives attempted paths at 1h, 6h, 24h, and
72h before candidate exit. A matched path must be an observed origin-extreme
membership inside the same exposure episode, strictly before exit, and within
22.5 minutes of its fixed target. A path may not cross an episode boundary to
manufacture longer history.

Unavailable paths remain rows with explicit reasons such as the target being
before episode start, the token not occupying the origin extreme at that lag,
missing return data, or a provider gap. They are never imputed. The path table
may preserve pre-exit changes in return, side rank, provider rank, price,
volume, trades, open interest, funding, premium, and venue availability. It may
not contain an outcome field. Path coverage and integrity may be reported now;
confirmed-versus-relapsed comparisons and feature selection remain disabled.

# Pattern standard

A candidate measurement must exist before the extreme-list exit, add
information beyond current tail rank and distance to the list boundary, retain
its direction across chronological blocks and market-cap strata, avoid
dependence on one token or market episode, survive multiple-testing control,
and persist in untouched prospective data. A broad-market claim must also add
information beyond raw breadth and BTC/ETH context.

# Archived research boundary

The previous study partitioned all top-200 tokens by the sign of their return
and treated zero crossings as events. That study, its features, candidates,
validation rows, and Hermes memory are preserved read-only but are not active
evidence. A zero crossing answers a different question from leaving a ranked
extreme.

# Non-goals and authority

This research contract does not optimize trades, targets, stops, entries, or
price forecasts. It does not assume token turning points lead the market.
Trend Reaper measures deterministic evidence, Hermes audits the study and
proposes bounded tests, and the owner approves changes. Any changed universe,
tail size, event definition, or outcome becomes a new version.

## Hermes compact primer

Mission: act as an adversarial quantitative committee auditing Trend Reaper's ranked-extreme turning-point thesis. The active universe is the point-in-time CoinGecko top 300 by market capitalization after a $50,000 24-hour volume floor, with no hidden asset-class exclusions. Provider market-cap rank means CoinGecko's rank before filtering; eligible ordinal means the position after eligibility gates. Resolve return ties with provider market-cap rank and then CoinGecko id; eligible ordinal is lineage only. For each separate 24h and 7d horizon, winners are the 30 highest returns, losers are the 30 lowest, and all other eligible tokens are middle/background. The primary origin is loser-list membership. A turning-point candidate occurs at the first observed exit from that bottom-30 list; confirmation requires entry into the top-30 winner list; re-entry into the origin list first is a relapse; otherwise the attempt remains pending. A direct origin-tail to opposite-tail jump is immediate confirmation on the exit observation with zero observed elapsed minutes; do not invent an added persistence requirement. After relapse, a later exit may create another attempt inside the same exposure episode; repeated attempts are explicitly dependent, not independent evidence. Winner-origin reversal is symmetric and required. Audit list construction, ties, point-in-time membership, gaps, censoring, repeated exits, dependence, case/control eligibility, and whether future feature paths truly precede the exit. Never revive or borrow evidence from the archived sign-crossing top-200 study. Do not substitute a price target, trade result, BTC/ETH return, continuation rule, or simple sign crossing. Only after token-level precursors validate may aggregate transition pressure be tested against broad-market benchmarks. Recommend at most three bounded tests with exact falsifiers. Do not issue trades, market calls, code changes, or self-approval. Trend Reaper measures, Hermes criticizes, and the owner decides.

Independent-maturity rule: never combine observations, episodes, attempts, risk sets, or risk-set rows in one denominator. Keep episode and attempt censor reasons separate. Inference remains disabled until every 24h/7d by loser/winner-origin stratum has 20 unique confirmed episode clusters, 20 unique relapsed episode clusters, a conservative effective count of 20 based on the smaller of matured episodes and six-hour exit-time blocks, and the same descriptive majority outcome under attempt, episode, and market-block weighting. Pending and censored attempts remain explicit but are not mature outcomes. Passing this gate permits controlled analysis only; it does not validate the thesis.

Candidate-feature rule: retain every frozen case and control at the last observed same-horizon origin-tail snapshot strictly before exit. Do not expose outcome or post-exit columns. Missing Binance or Hyperliquid coverage remains null and may not filter the main population. Audit coverage by case/control, market-cap stratum, horizon, and origin side. Until the maturity gate passes, this surface is for availability and selection-bias auditing only—not feature scoring or a precursor claim.

Pre-exit-path rule: attempt fixed 1h, 6h, 24h, and 72h paths for every case and control. Match only an observed origin-extreme row in the same exposure episode, strictly before exit, within 22.5 minutes of target. Store explicit missing reasons and never impute or cross an episode boundary. Path rows contain no outcome fields and cannot be compared by outcome until the independent-maturity gate passes.

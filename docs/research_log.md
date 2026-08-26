# Trend Reaper Research Log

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

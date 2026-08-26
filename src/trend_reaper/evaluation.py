from __future__ import annotations

from collections import Counter
from statistics import mean, median
from typing import Any, Callable


HYPOTHESES = (
    ("loser_rebound_long", "Loser rebound long"),
    ("loser_continuation_short", "Loser continuation short"),
    ("winner_continuation_long", "Winner continuation long"),
    ("winner_reversal_short", "Winner reversal short"),
) + tuple((f"{key}_{window}", f"{label} · {window}") for window in ("24h", "7d") for key, label in (
    ("loser_rebound_long", "Loser rebound long"),
    ("loser_continuation_short", "Loser continuation short"),
    ("winner_continuation_long", "Winner continuation long"),
    ("winner_reversal_short", "Winner reversal short"),
))


def _metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    closed = [row for row in rows if row.get("status") == "closed" and row.get("return_pct") is not None]
    returns = [float(row["return_pct"]) for row in closed]
    pnl = [float(row.get("pnl") or 0) for row in closed]
    profits = sum(value for value in pnl if value > 0)
    losses = abs(sum(value for value in pnl if value < 0))
    equity = peak = drawdown = 0.0
    for value in pnl:
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    return {
        "trades": len(closed),
        "uniqueCoins": len({row["coin"] for row in closed}),
        "wins": sum(value > 0 for value in pnl),
        "winRate": sum(value > 0 for value in pnl) / len(pnl) if pnl else None,
        "averageReturn": mean(returns) if returns else None,
        "medianReturn": median(returns) if returns else None,
        "profitFactor": profits / losses if losses else None,
        "netPnl": sum(pnl),
        "maxDrawdown": drawdown,
        "exitReasons": dict(Counter(row.get("exit_reason") or "unknown" for row in closed)),
    }


def _condition_metrics(rows: list[dict[str, Any]], predicate: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    return _metrics([row for row in rows if predicate(row)])


def _median_value(rows: list[dict[str, Any]], key: str) -> float | None:
    values = [float(row[key]) for row in rows if row.get(key) is not None]
    return median(values) if values else None


def _feature_comparison(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    definitions = (
        ("signal_rank", "Signal rank"),
        ("signal_change_1h", "1h momentum (%)"),
        ("signal_change_24h", "24h move (%)"),
        ("signal_change_7d", "7d trend (%)"),
        ("hl_day_notional_volume", "HL daily volume ($)"),
        ("total_volume", "CoinGecko daily volume ($)"),
        ("hl_open_interest_notional", "HL open interest ($)"),
        ("hl_funding", "HL funding"),
        ("btc_return_24h", "BTC 24h return (%)"),
        ("btc_return_7d", "BTC 7d return (%)"),
    )
    winners = [row for row in rows if float(row.get("pnl") or 0) > 0]
    losers = [row for row in rows if float(row.get("pnl") or 0) <= 0]
    comparisons = []
    for key, label in definitions:
        win_values = [float(row[key]) for row in winners if row.get(key) is not None]
        loss_values = [float(row[key]) for row in losers if row.get(key) is not None]
        if not win_values or not loss_values:
            continue
        comparisons.append({
            "key": key,
            "label": label,
            "winnerMedian": median(win_values),
            "loserMedian": median(loss_values),
            "winnerAverage": mean(win_values),
            "loserAverage": mean(loss_values),
            "winnerCoverage": len(win_values),
            "loserCoverage": len(loss_values),
        })
    return comparisons


def _pattern_candidates(discovery: list[dict[str, Any]], validation: list[dict[str, Any]]) -> list[dict[str, Any]]:
    numeric = lambda key: [float(row[key]) for row in discovery if row.get(key) is not None]
    volume_values = numeric("hl_day_notional_volume")
    cg_volume_values = numeric("total_volume")
    volume_mid = median(volume_values) if volume_values else None
    cg_volume_mid = median(cg_volume_values) if cg_volume_values else None
    definitions: list[tuple[str, str, Callable[[dict[str, Any]], bool]]] = [
        ("rank_top_10", "Signal ranked in top 10", lambda row: int(row["signal_rank"]) <= 10),
        ("rank_11_20", "Signal ranked 11–20", lambda row: int(row["signal_rank"]) > 10),
        ("one_hour_positive", "1h momentum positive", lambda row: row.get("signal_change_1h") is not None and float(row["signal_change_1h"]) > 0),
        ("one_hour_nonpositive", "1h momentum flat or negative", lambda row: row.get("signal_change_1h") is not None and float(row["signal_change_1h"]) <= 0),
        ("seven_day_positive", "7d trend positive", lambda row: row.get("signal_change_7d") is not None and float(row["signal_change_7d"]) > 0),
        ("seven_day_nonpositive", "7d trend flat or negative", lambda row: row.get("signal_change_7d") is not None and float(row["signal_change_7d"]) <= 0),
        ("funding_positive", "Funding positive", lambda row: row.get("hl_funding") is not None and float(row["hl_funding"]) > 0),
        ("funding_nonpositive", "Funding flat or negative", lambda row: row.get("hl_funding") is not None and float(row["hl_funding"]) <= 0),
        ("btc_bull", "BTC 4h EMA regime bullish", lambda row: row.get("btc_ema_regime") == "bull"),
        ("btc_bear", "BTC 4h EMA regime bearish", lambda row: row.get("btc_ema_regime") == "bear"),
        ("btc_24h_positive", "BTC 24h return positive", lambda row: row.get("btc_return_24h") is not None and float(row["btc_return_24h"]) > 0),
        ("btc_24h_nonpositive", "BTC 24h return flat or negative", lambda row: row.get("btc_return_24h") is not None and float(row["btc_return_24h"]) <= 0),
    ]
    if volume_mid is not None:
        definitions.extend([
            ("hl_volume_high", "HL volume above discovery median", lambda row, mid=volume_mid: row.get("hl_day_notional_volume") is not None and float(row["hl_day_notional_volume"]) >= mid),
            ("hl_volume_low", "HL volume below discovery median", lambda row, mid=volume_mid: row.get("hl_day_notional_volume") is not None and float(row["hl_day_notional_volume"]) < mid),
        ])
    if cg_volume_mid is not None:
        definitions.extend([
            ("cg_volume_high", "CoinGecko volume above discovery median", lambda row, mid=cg_volume_mid: row.get("total_volume") is not None and float(row["total_volume"]) >= mid),
            ("cg_volume_low", "CoinGecko volume below discovery median", lambda row, mid=cg_volume_mid: row.get("total_volume") is not None and float(row["total_volume"]) < mid),
        ])
    baseline = _metrics(discovery)
    patterns = []
    for key, label, predicate in definitions:
        found = _condition_metrics(discovery, predicate)
        checked = _condition_metrics(validation, predicate)
        if found["trades"] < 5:
            continue
        lift = None
        if found["averageReturn"] is not None and baseline["averageReturn"] is not None:
            lift = found["averageReturn"] - baseline["averageReturn"]
        patterns.append({"key": key, "label": label, "discovery": found, "validation": checked, "averageReturnLift": lift})
    patterns.sort(key=lambda item: (item["discovery"]["averageReturn"] or -999, item["discovery"]["trades"]), reverse=True)
    return patterns


def evaluate_hypotheses(trades: list[dict[str, Any]], discovery_size: int = 30) -> list[dict[str, Any]]:
    evaluations = []
    for strategy, label in HYPOTHESES:
        closed = sorted(
            [row for row in trades if row.get("strategy") == strategy and row.get("status") == "closed"],
            key=lambda row: (row.get("exit_time") or "", int(row.get("id") or 0)),
        )
        discovery = closed[:discovery_size]
        validation = closed[discovery_size:]
        discovery_metrics = _metrics(discovery)
        validation_metrics = _metrics(validation)
        overall = _metrics(closed)
        first_half = _metrics(discovery[: len(discovery) // 2])
        second_half = _metrics(discovery[len(discovery) // 2 :])
        discovery_pass = (
            len(discovery) >= discovery_size
            and (discovery_metrics["averageReturn"] or 0) > 0
            and (discovery_metrics["profitFactor"] or 0) > 1
        )
        if len(discovery) < discovery_size:
            status = "collecting"
            verdict = f"Collect {discovery_size - len(discovery)} more completed trades before initial review."
        elif len(validation) < discovery_size:
            status = "validation" if discovery_pass else "needs_review"
            verdict = (
                "Discovery expectancy is positive. Freeze the rules and collect an independent validation cohort."
                if discovery_pass else
                "The initial sample did not show positive expectancy and profit factor together. Investigate subpatterns without changing this frozen baseline."
            )
        else:
            validation_pass = (validation_metrics["averageReturn"] or 0) > 0 and (validation_metrics["profitFactor"] or 0) > 1
            status = "supported" if discovery_pass and validation_pass else "rejected"
            verdict = "Discovery and validation are both positive." if status == "supported" else "The frozen rule did not remain positive through validation."
        evaluations.append({
            "strategy": strategy,
            "label": label,
            "status": status,
            "verdict": verdict,
            "discoveryTarget": discovery_size,
            "overall": overall,
            "discovery": discovery_metrics,
            "validation": validation_metrics,
            "stability": {"firstHalf": first_half, "secondHalf": second_half},
            "patterns": _pattern_candidates(discovery, validation),
            "thresholds": {
                "hlVolumeMedian": _median_value(discovery, "hl_day_notional_volume"),
                "cgVolumeMedian": _median_value(discovery, "total_volume"),
            },
            "featureComparison": _feature_comparison(discovery),
            "discoveryTradeIds": [row["id"] for row in discovery],
            "validationTradeIds": [row["id"] for row in validation],
        })
    return evaluations

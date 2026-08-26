from __future__ import annotations

from itertools import combinations
from statistics import median
from typing import Any, Callable


SETUPS = tuple((f"{key}_{window}", f"{label} · {window}", side, window, direction) for window in ("24h", "7d") for key, label, side, direction in (("winner_continuation_long", "Winner continuation long", "winner", 1), ("winner_reversal_short", "Winner reversal short", "winner", -1), ("loser_rebound_long", "Loser rebound long", "loser", 1), ("loser_continuation_short", "Loser continuation short", "loser", -1)))


def _outcome(row: dict[str, Any], direction: int, target: float = 2, stop: float = 1) -> float | None:
    bars = row.get("bars") or []
    if not bars:
        return None
    entry = float(bars[0][0])
    target_price, stop_price = entry * (1 + direction * target / 100), entry * (1 - direction * stop / 100)
    for _, high, low, _ in bars:
        stop_hit = low <= stop_price if direction == 1 else high >= stop_price
        target_hit = high >= target_price if direction == 1 else low <= target_price
        if stop_hit:
            return -stop / 100 - 0.001
        if target_hit:
            return target / 100 - 0.001
    return None


def _metrics(rows: list[dict[str, Any]], direction: int) -> dict[str, Any]:
    returns_24 = [value for row in rows if (value := _outcome(row, direction)) is not None]
    returns_72 = returns_24
    coins: dict[str, int] = {}
    for row in rows:
        coins[row["coin"]] = coins.get(row["coin"], 0) + 1
    count = len(returns_72)
    return {
        "trades": count,
        "uniqueAssets": len(coins),
        "winRate24h": sum(value > 0 for value in returns_24) / len(returns_24) if returns_24 else None,
        "winRate72h": sum(value > 0 for value in returns_72) / count if count else None,
        "average24h": sum(returns_24) / len(returns_24) if returns_24 else None,
        "average72h": sum(returns_72) / count if count else None,
        "largestAssetShare": max(coins.values(), default=0) / count if count else 0,
        "resolved": count,
        "timeouts": len(rows) - count,
    }


def _feature_catalog(rows: list[dict[str, Any]], window: str) -> list[tuple[str, str, Callable[[dict[str, Any]], bool], dict[str, Any]]]:
    hl_values = sorted(float(row["hl_day_notional_volume"]) for row in rows if row.get("hl_day_notional_volume") is not None)
    cg_values = sorted(float(row["cg_volume"]) for row in rows if row.get("cg_volume") is not None)
    hl_mid = median(hl_values) if hl_values else None
    cg_mid = median(cg_values) if cg_values else None
    features: list[tuple[str, str, Callable[[dict[str, Any]], bool], dict[str, Any]]] = []
    for cutoff in (10, 20, 30):
        features.append((f"rank_le_{cutoff}", f"Rank ≤ {cutoff}", lambda row, n=cutoff: int(row["signal_rank"]) <= n, {"maxRank": cutoff}))
    move_field = "signal_change_7d" if window == "7d" else "signal_change_24h"
    for cutoff in (3, 5, 8, 12):
        features.append((f"move_ge_{cutoff}", f"{window} move ≥ {cutoff}%", lambda row, n=cutoff, f=move_field: row.get(f) is not None and abs(float(row[f])) >= n, {"minMove": cutoff}))
    for field, key, label in (("signal_change_1h", "oneHour", "1h momentum"), ("signal_change_7d", "sevenDay", "7d trend"), ("hl_funding", "funding", "Funding"), ("btc_return_24h", "btcMove", "BTC 24h move")):
        features.append((f"{key}_positive", f"{label} positive", lambda row, f=field: row.get(f) is not None and float(row[f]) > 0, {key: "positive"}))
        features.append((f"{key}_nonpositive", f"{label} flat/negative", lambda row, f=field: row.get(f) is not None and float(row[f]) <= 0, {key: "nonpositive"}))
    for regime in ("bull", "bear"):
        features.append((f"btc_{regime}", f"BTC EMA regime {regime}", lambda row, value=regime: row.get("btc_ema_regime") == value, {"btcRegime": regime}))
    if hl_mid is not None:
        features.extend((("hl_below", "HL volume below median", lambda row, m=hl_mid: row.get("hl_day_notional_volume") is not None and float(row["hl_day_notional_volume"]) < m, {"hlVolume": "below", "hlVolumeMedian": hl_mid}), ("hl_above", "HL volume at/above median", lambda row, m=hl_mid: row.get("hl_day_notional_volume") is not None and float(row["hl_day_notional_volume"]) >= m, {"hlVolume": "above", "hlVolumeMedian": hl_mid})))
    if cg_mid is not None:
        features.extend((("cg_below", "CoinGecko volume below median", lambda row, m=cg_mid: row.get("cg_volume") is not None and float(row["cg_volume"]) < m, {"cgVolume": "below", "cgVolumeMedian": cg_mid}), ("cg_above", "CoinGecko volume at/above median", lambda row, m=cg_mid: row.get("cg_volume") is not None and float(row["cg_volume"]) >= m, {"cgVolume": "above", "cgVolumeMedian": cg_mid})))
    return features


def build_pattern_funnel(signals: list[dict[str, Any]]) -> dict[str, Any]:
    report: list[dict[str, Any]] = []
    for strategy, label, side, window, direction in SETUPS:
        parent = sorted((row for row in signals if row.get("signal_side") == side and row.get("signal_window", "24h") == window), key=lambda row: row["signal_time"])
        discovery_end, selection_end = int(len(parent) * 0.6), int(len(parent) * 0.8)
        train, selection, holdout = parent[:discovery_end], parent[discovery_end:selection_end], parent[selection_end:]
        parent_train, parent_selection, parent_holdout = _metrics(train, direction), _metrics(selection, direction), _metrics(holdout, direction)
        features = _feature_catalog(train, window)
        candidates: list[dict[str, Any]] = []
        for size in (1, 2):
            for chosen in combinations(features, size):
                keys = [item[0] for item in chosen]
                if any(key.endswith("positive") and key.replace("positive", "nonpositive") in keys for key in keys):
                    continue
                families = ["rank" if key.startswith("rank_") else "move" if key.startswith("move_") else key.rsplit("_", 1)[0] for key in keys]
                if len(families) != len(set(families)):
                    continue
                selected_train = [row for row in train if all(item[2](row) for item in chosen)]
                selected_validation = [row for row in selection if all(item[2](row) for item in chosen)]
                selected_holdout = [row for row in holdout if all(item[2](row) for item in chosen)]
                discovery = _metrics(selected_train, direction)
                selected = _metrics(selected_validation, direction)
                final_holdout = _metrics(selected_holdout, direction)
                if discovery["trades"] < 40 or selected["trades"] < 15 or discovery["uniqueAssets"] < 8 or discovery["largestAssetShare"] > 0.20:
                    continue
                folds = [selected_train[: len(selected_train)//3], selected_train[len(selected_train)//3: 2*len(selected_train)//3], selected_train[2*len(selected_train)//3:]]
                positive_folds = sum((_metrics(fold, direction)["average72h"] or -1) > 0 for fold in folds)
                lift = (selected["average72h"] or 0) - (parent_selection["average72h"] or 0)
                stable = positive_folds >= 2 and (discovery["winRate72h"] or 0) >= .50 and (selected["winRate72h"] or 0) >= .50 and lift > 0
                filters: dict[str, Any] = {"signalWindow": window, "minRank": 1, "maxRank": 50, "minMove": 0, "oneHour": "all", "sevenDay": "all", "funding": "all", "btcMove": "all", "btcRegime": "all", "hlVolume": "all", "cgVolume": "all", "asset": ""}
                thresholds = {"hlVolumeMedian": None, "cgVolumeMedian": None}
                for item in chosen:
                    for key, value in item[3].items():
                        if key.endswith("Median"):
                            thresholds[key] = value
                        else:
                            filters[key] = value
                score = lift + (selected["average72h"] or -1) + positive_folds * 0.002 - discovery["largestAssetShare"] * 0.01
                candidates.append({"id": "+".join(keys), "conditions": [item[1] for item in chosen], "filters": filters, "thresholds": thresholds, "discovery": discovery, "validation": selected, "finalHoldout": final_holdout, "positiveFolds": positive_folds, "liftVsParent": lift, "status": "challenger" if stable else "observation", "score": score})
        candidates.sort(key=lambda item: (item["status"] == "challenger", item["score"]), reverse=True)
        report.append({"strategy": strategy, "label": label, "side": side, "signalWindow": window, "direction": direction, "parentDiscovery": parent_train, "parentValidation": parent_selection, "parentFinalHoldout": parent_holdout, "challengers": candidates[:8], "searchedConditions": len(features), "maxCombinationSize": 2})
    return {"version": "controlled_subpatterns_v4_2pct_1pct", "rules": "One- and two-condition entry subgroups; 2% target before 1% stop (2:1); timeouts are unresolved; 60% discovery, 20% selection, 20% final holdout.", "strategies": report}

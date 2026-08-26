from __future__ import annotations

from collections import defaultdict
from typing import Any


def normalized_symbol(symbol: str) -> tuple[str, float]:
    raw = symbol.strip()
    if raw.startswith("k") and len(raw) > 1 and raw[1:].isupper():
        return raw[1:].upper(), 1_000.0
    upper = raw.upper()
    for prefix, multiplier in (("1000", 1_000.0), ("1M", 1_000_000.0)):
        if upper.startswith(prefix) and len(upper) > len(prefix):
            return upper[len(prefix) :], multiplier
    return upper, 1.0


def match_markets(coingecko: list[dict[str, Any]], hyperliquid: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cg_by_symbol: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for market in coingecko:
        cg_by_symbol[str(market.get("symbol", "")).upper()].append(market)
    for candidates in cg_by_symbol.values():
        candidates.sort(key=lambda item: item.get("market_cap_rank") or 10**9)

    matches: list[dict[str, Any]] = []
    for market in hyperliquid:
        if market["dex"]:  # HIP-3 includes equities/indices; exclude it from crypto loser research.
            continue
        symbol, multiplier = normalized_symbol(market["symbol"])
        candidates = cg_by_symbol.get(symbol, [])
        if not candidates:
            continue
        best = candidates[0]
        matches.append(
            {
                "coin": market["coin"],
                "cg_id": best["id"],
                "symbol": symbol,
                "multiplier": multiplier,
                "match_confidence": "exact_unique" if len(candidates) == 1 else "symbol_ranked",
                "candidate_count": len(candidates),
                "market_cap_rank": best.get("market_cap_rank"),
                "cg_price": best.get("current_price"),
                "change_1h": best.get("price_change_percentage_1h_in_currency"),
                "change_24h": best.get("price_change_percentage_24h_in_currency"),
                "change_7d": best.get("price_change_percentage_7d_in_currency"),
                "market_cap": best.get("market_cap"),
                "total_volume": best.get("total_volume"),
                **{f"hl_{key}": value for key, value in market.items() if key not in {"coin", "symbol"}},
            }
        )
    return matches


def rank_extremes(matches: list[dict[str, Any]], limit: int = 100) -> list[dict[str, Any]]:
    valid = [item for item in matches if item.get("change_24h") is not None]
    # Direction is an invariant, not a relative label. A positive asset can
    # never enter loser research and a negative asset can never enter winner
    # research, even when the whole market moves in one direction.
    losers = sorted(
        (item for item in valid if float(item["change_24h"]) < 0),
        key=lambda item: item["change_24h"],
    )[:limit]
    winners = sorted(
        (item for item in valid if float(item["change_24h"]) > 0),
        key=lambda item: item["change_24h"], reverse=True,
    )[:limit]
    output: list[dict[str, Any]] = []
    for side, ranked in (("loser", losers), ("winner", winners)):
        for rank, item in enumerate(ranked, 1):
            output.append({**item, "side": side, "extreme_rank": rank})
    return output


def rank_research_signals(matches: list[dict[str, Any]], limit: int = 50) -> list[dict[str, Any]]:
    """Rank actual positive/negative CoinGecko movers independently for 24h and 7d research."""
    output: list[dict[str, Any]] = []
    for window, field in (("24h", "change_24h"), ("7d", "change_7d")):
        valid = [item for item in matches if item.get(field) is not None]
        groups = (
            ("loser", sorted((x for x in valid if float(x[field]) < 0), key=lambda x: x[field])[:limit]),
            ("winner", sorted((x for x in valid if float(x[field]) > 0), key=lambda x: x[field], reverse=True)[:limit]),
        )
        for side, ranked in groups:
            for rank, item in enumerate(ranked, 1):
                output.append({**item, "side": side, "signal_window": window, "extreme_rank": rank})
    return output

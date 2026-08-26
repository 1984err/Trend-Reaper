from __future__ import annotations

import json
from pathlib import Path
from typing import Any


DEFAULT_RULES_PATH = Path("data/alert-rules.json")


def load_alert_rules(path: str | Path = DEFAULT_RULES_PATH) -> list[dict[str, Any]]:
    rule_path = Path(path)
    if not rule_path.exists():
        return []
    try:
        payload = json.loads(rule_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return [rule for rule in payload if isinstance(rule, dict) and rule.get("enabled", True)] if isinstance(payload, list) else []


def matches_alert_rule(item: dict[str, Any], rule: dict[str, Any], btc_context: dict[str, Any] | None) -> bool:
    filters = rule.get("filters") or {}
    expected_side = rule.get("signalSide")
    if expected_side and item.get("side") != expected_side:
        return False
    expected_window = (rule.get("filters") or {}).get("signalWindow", "24h")
    if item.get("signal_window", "24h") != expected_window:
        return False
    rank = int(item.get("extreme_rank") or 999)
    if rank < int(filters.get("minRank", 1)) or rank > int(filters.get("maxRank", 20)):
        return False
    move_field = "change_7d" if expected_window == "7d" else "change_24h"
    if abs(float(item.get(move_field) or 0)) < float(filters.get("minMove", 0)):
        return False
    checks = (
        ("oneHour", item.get("change_1h")),
        ("sevenDay", item.get("change_7d")),
        ("funding", item.get("hl_funding")),
        ("btcMove", (btc_context or {}).get("return_24h")),
    )
    for key, value in checks:
        choice = filters.get(key, "all")
        if choice in {"all", "any"}:
            continue
        if choice == "known":
            if value is None:
                return False
            continue
        if choice == "unknown":
            if value is not None:
                return False
            continue
        if value is None or (choice == "positive") != (float(value) > 0):
            return False
    regime = filters.get("btcRegime", "all")
    if regime != "all":
        value = (btc_context or {}).get("ema_regime")
        if (regime == "known" and value is None) or (regime == "unknown" and value is not None):
            return False
        if regime not in {"known", "unknown"} and value != regime:
            return False
    for key, field, threshold_key in (
        ("hlVolume", "hl_day_notional_volume", "hlVolumeMedian"),
        ("cgVolume", "total_volume", "cgVolumeMedian"),
    ):
        choice = filters.get(key, "all")
        if choice == "all":
            continue
        value = item.get(field)
        threshold = (rule.get("thresholds") or {}).get(threshold_key)
        if value is None or threshold is None:
            return False
        below = float(value) < float(threshold)
        if (choice == "below") != below:
            return False
    asset = str(filters.get("asset") or "").strip().lower()
    return not asset or asset in str(item.get("coin") or "").lower()

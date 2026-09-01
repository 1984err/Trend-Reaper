from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from math import comb
from statistics import mean
from typing import Any


STATE_VERSION = "hierarchical-market-state-v1"
CONFIRMATION_VERSION = "horizon-confirmation-v2"


def deduplicate_near_runs(history: list[dict[str, Any]], minimum_seconds: int = 300) -> tuple[list[dict[str, Any]], int]:
    """Keep the later of accidental near-identical runs without deleting raw evidence."""
    clean: list[dict[str, Any]]=[]; removed=0
    for point in history:
        if clean and (datetime.fromisoformat(point["capturedAt"])-datetime.fromisoformat(clean[-1]["capturedAt"])).total_seconds()<minimum_seconds:
            clean[-1]=point; removed+=1
        else:
            clean.append(point)
    return clean,removed


def _number(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def hourly_points(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the final observation in each UTC hour to limit serial duplication."""
    buckets: dict[str, dict[str, Any]] = {}
    for point in history:
        stamp = datetime.fromisoformat(point["capturedAt"])
        buckets[stamp.replace(minute=0, second=0, microsecond=0).isoformat()] = point
    return [buckets[key] for key in sorted(buckets)]


def slope_pp(history: list[dict[str, Any]], feature: str, hours: int = 6) -> float | None:
    """OLS change in percentage points over `hours`, using hourly observations."""
    points = hourly_points(history)
    if not points:
        return None
    end = datetime.fromisoformat(points[-1]["capturedAt"])
    sample = [
        (-(end - datetime.fromisoformat(point["capturedAt"])).total_seconds() / 3600, _number(point.get(feature)))
        for point in points
        if (end - datetime.fromisoformat(point["capturedAt"])).total_seconds() / 3600 <= hours
    ]
    sample = [(x, y) for x, y in sample if y is not None]
    if len(sample) < 4 or sample[-1][0] - sample[0][0] < min(3, hours / 2):
        return None
    x_bar, y_bar = mean(x for x, _ in sample), mean(y for _, y in sample)
    denominator = sum((x - x_bar) ** 2 for x, _ in sample)
    if denominator == 0:
        return None
    hourly = sum((x - x_bar) * (y - y_bar) for x, y in sample) / denominator
    return hourly * hours


def breadth_counts(assets: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    for label, field in (("1h", "change1h"), ("24h", "change24h"), ("7d", "change7d")):
        values = [_number(asset.get(field)) for asset in assets]
        values = [value for value in values if value is not None]
        result[label] = {
            "positive": sum(value > 0 for value in values),
            "negative": sum(value < 0 for value in values),
            "unchanged": sum(value == 0 for value in values),
            "eligible": len(values),
            "role": "descriptive_sign_context_only",
        }
    return result


def classify_market(latest: dict[str, Any], slopes: dict[str, float | None], context: dict[str, Any]) -> dict[str, Any]:
    b1, b24, b7 = (_number(latest.get(key)) for key in ("breadth1h", "breadth24h", "breadth7d"))
    s24, s7 = slopes.get("breadth24h"), slopes.get("breadth7d")
    if b7 is None:
        structure = "unknown"
    elif b7 >= 65:
        structure = "bullish_deteriorating" if s7 is not None and s7 <= -10 else "bullish"
    elif b7 <= 35:
        structure = "bearish_recovering" if s7 is not None and s7 >= 10 else "bearish"
    else:
        structure = "transitional"

    if b24 is None:
        phase = "unknown"
    elif b24 >= 55:
        phase = "expansion_fading" if s24 is not None and s24 <= -10 else "expanding"
    elif b24 < 40:
        recovery_evidence = sum(((b1 or 0) >= 60, s24 is not None and s24 >= 8))
        phase = "pullback_rebounding" if structure.startswith("bullish") and recovery_evidence >= 1 else "deteriorating"
    else:
        phase = "recovering" if (b1 or 0) >= 60 or (s24 is not None and s24 >= 8) else "consolidating"

    if b1 is None:
        impulse = "unknown"
    elif b1 >= 60:
        impulse = "rebounding" if b24 is not None and b24 < 50 else "strengthening"
    elif b1 <= 40:
        impulse = "weakening" if b24 is None or b24 < 50 else "fading"
    else:
        impulse = "mixed"

    volume_values = [_number(latest.get(key)) for key in ("cgVolumeBreadth", "binanceVolumeBreadth", "hlVolumeBreadth")]
    volume_values = [value for value in volume_values if value is not None]
    volume_consensus = mean(volume_values) if volume_values else None
    oi_breadth = _number(latest.get("oiIncreasingBreadth"))
    top50 = _number(latest.get("top50Breadth24h"))
    cap_weighted = _number(latest.get("marketCapWeightedBreadth24h"))
    largest_weight = _number(latest.get("marketCapLargestWeightShare"))
    leave_largest_impact = _number(latest.get("marketCapBreadthLeaveLargestImpact"))
    cap_dominance_risk = largest_weight is None or largest_weight > 50 or (leave_largest_impact is not None and leave_largest_impact > 20) or latest.get("marketCapBreadthAgreementFlip") is True
    if phase in {"expanding", "recovering", "pullback_rebounding"}:
        confirmation_direction = "positive"
    elif phase in {"deteriorating", "expansion_fading"}:
        confirmation_direction = "negative"
    else:
        confirmation_direction = "neutral"

    def directional_bucket(value: float | None) -> str | None:
        if value is None:
            return None
        return "positive" if value >= 55 else "negative" if value < 40 else "neutral"

    checks = {
        "top50": None if top50 is None else directional_bucket(top50) == confirmation_direction,
        "marketCapWeighted": None if cap_weighted is None or cap_dominance_risk else directional_bucket(cap_weighted) == confirmation_direction,
    }
    usable = [value for value in checks.values() if value is not None]
    confirmation = "unavailable" if not usable else "confirmed" if all(usable) else "partial" if any(usable) else "unconfirmed"
    agreeing = [name for name,value in checks.items() if value is True]
    unavailable = [name for name,value in checks.items() if value is None]
    confirmation_text = (
        f"{', '.join(agreeing) if agreeing else 'No eligible breadth check'} agrees with the descriptive 24h {confirmation_direction} condition"
        + (f"; {', '.join(unavailable)} unavailable" if unavailable else "")
        if usable else f"24h {confirmation_direction} condition has no eligible directional breadth check"
    )
    participation = {
        "volume": {"value": volume_consensus, "state": None if volume_consensus is None else "broad" if volume_consensus >= 50 else "narrow"},
        "openInterest": {"value": oi_breadth, "state": None if oi_breadth is None else "broad" if oi_breadth >= 50 else "narrow"},
        "meaning": "Participation intensity only; volume and open interest do not supply price direction.",
    }

    macro = context.get("freshness", {})
    macro_usable = bool(macro.get("macroSynchronized"))
    sp500 = context.get("sp500") or {}
    vix = context.get("vix") or {}
    us10y = context.get("us10y") or {}
    macro_score = None
    if macro_usable:
        votes = [
            1 if _number(sp500.get("return_5d")) is not None and _number(sp500.get("return_5d")) > 0 else -1,
            1 if _number(vix.get("change_1d")) is not None and _number(vix.get("change_1d")) < 0 else -1,
            1 if _number(us10y.get("change_5d")) is not None and _number(us10y.get("change_5d")) <= 0 else -1,
        ]
        macro_score = sum(votes)

    summary = f"{structure.replace('_', ' ').title()} structure; {phase.replace('_', ' ')} phase; {impulse.replace('_', ' ')} impulse. {confirmation_text}."
    return {
        "version": STATE_VERSION,
        "structure": structure,
        "phase": phase,
        "impulse": impulse,
        "confirmation": confirmation,
        "confirmationVersion": CONFIRMATION_VERSION,
        "confirmationTarget": {"horizon": "24h", "condition": phase, "direction": confirmation_direction},
        "confirmationText": confirmation_text,
        "participation": participation,
        "summary": summary,
        "slopes": slopes,
        "volumeConsensus": volume_consensus,
        "confirmationChecks": checks,
        "confirmationExclusions":["marketCapWeighted: constituent-dominance diagnostic is unavailable or failed the provisional safety guard"] if cap_dominance_risk else [],
        "macro": {"usable": macro_usable, "riskScore": macro_score, "role": "conditioner_not_directional_trigger"},
        "formula": {
            "structure": "7d breadth level plus 6h OLS slope; >=65 bullish, <=35 bearish, slope magnitude >=10pp/6h flags deterioration/recovery",
            "phase": "descriptive 24h breadth level plus its slope and 1h breadth; no sign-crossing transition is used",
            "impulse": "1h breadth; >=60 strengthening/rebounding, <=40 weakening/fading",
            "confirmation": "24h phase direction is compared with top-50 and dominance-safe cap-weighted breadth; >=55 positive, <40 negative, otherwise neutral. Volume and OI describe participation intensity only.",
        },
        "decisionTable": {
            "requiredInputs":["breadth7d","breadth24h","breadth1h"],
            "optionalInputs":{"breadth7dSlope6h":"null does not trigger deterioration/recovery","breadth24hSlope6h":"null contributes no recovery/fading evidence"},
            "structure":[">=65 bullish, except slope<=-10 bullish_deteriorating","<=35 bearish, except slope>=10 bearish_recovering","35-65 transitional","missing 7d unknown"],
            "phase":[">=55 broad participation, except slope<=-10 participation fading","<40 and strong 7d structure: pullback rebounding when 1h>=60 or 24h slope>=8; otherwise deteriorating","40-55 recovering when 1h>=60 or 24h slope>=8; otherwise consolidating","missing 24h unknown"],
            "impulse":[">=60 strengthening, or rebounding when 24h<50","<=40 weakening, or fading when 24h>=50","40-60 mixed","missing 1h unknown"],
            "semanticPolicy":"Structure describes 7d condition, phase describes 24h movement, impulse describes 1h movement. Conflicting labels are permitted and are not a forecast.",
        },
        "directionalClaim": {"status": "withheld", "reason": "A descriptive state is not a forecast until this exact composite has independent prospective lift over its base rate."},
    }


def stratified_asset_sample(assets: list[dict[str, Any]], per_group: int = 8) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    ranked = sorted(assets, key=lambda item: item.get("universeRank") or 10**9)
    groups["top50"] = ranked[:per_group]
    groups["midCaps"] = ranked[50:50 + per_group]
    by_24h = sorted(assets, key=lambda item: _number(item.get("change24h")) or 0)
    groups["largestLosers"] = by_24h[:per_group]
    groups["largestWinners"] = list(reversed(by_24h[-per_group:]))
    groups["turningUp"] = sorted(
        [item for item in assets if (_number(item.get("change24h")) or 0) < 0 < (_number(item.get("change1h")) or 0)],
        key=lambda item: _number(item.get("change1h")) or 0,
        reverse=True,
    )[:per_group]
    return dict(groups)


def independent_episode_table(history: list[dict[str, Any]], horizon_hours: int = 24) -> list[dict[str, Any]]:
    """Create non-overlapping composite-state episodes with point-in-time outcomes."""
    points = hourly_points(history)
    episodes: list[dict[str, Any]] = []
    last_start: datetime | None = None
    last_signature: tuple[str, str, str, str] | None = None
    for index, point in enumerate(points):
        prefix = points[: index + 1]
        slopes = {key: slope_pp(prefix, key) for key in ("breadth1h", "breadth24h", "breadth7d")}
        state = classify_market(point, slopes, point.get("macroContext") or {})
        signature = tuple(state[key] for key in ("structure", "phase", "impulse", "confirmation"))
        started = datetime.fromisoformat(point["capturedAt"])
        if last_start is not None and (started - last_start).total_seconds() / 3600 < horizon_hours:
            continue
        if signature == last_signature:
            continue
        future = next(
            (
                candidate for candidate in points[index + 1:]
                if horizon_hours <= (datetime.fromisoformat(candidate["capturedAt"]) - started).total_seconds() / 3600 <= horizon_hours + 2
                and candidate.get("btcPrice") is not None
            ),
            None,
        )
        outcome = None
        if future is not None and point.get("btcPrice"):
            outcome = float(future["btcPrice"]) / float(point["btcPrice"]) - 1
        latest_age = (datetime.fromisoformat(points[-1]["capturedAt"]) - started).total_seconds() / 3600
        status = "matured" if outcome is not None else "pending" if latest_age <= horizon_hours + 2 else "censored"
        episodes.append({
            "startedAt": point["capturedAt"],
            "structure": state["structure"], "phase": state["phase"], "impulse": state["impulse"],
            "confirmation": state["confirmation"], "breadth1h": point.get("breadth1h"),
            "breadth24h": point.get("breadth24h"), "breadth7d": point.get("breadth7d"),
            "slope1h": slopes["breadth1h"], "slope24h": slopes["breadth24h"], "slope7d": slopes["breadth7d"],
            "macroRiskScore": state["macro"]["riskScore"],
            "marketCapLargestConstituent":point.get("marketCapLargestConstituent"),
            "marketCapLargestWeightShare":point.get("marketCapLargestWeightShare"),
            "marketCapTopFiveWeightShare":point.get("marketCapTopFiveWeightShare"),
            "marketCapBreadthLeaveLargestImpact":point.get("marketCapBreadthLeaveLargestImpact"),
            "marketCapBreadthAgreementFlip":point.get("marketCapBreadthAgreementFlip"),
            "btcForward24h": outcome, "outcomeStatus": status,
        })
        last_start, last_signature = started, signature
    matured = [episode for episode in episodes if episode["btcForward24h"] is not None]
    base_positive = sum(episode["btcForward24h"] > 0 for episode in matured) / len(matured) if matured else None
    for episode in episodes:
        episode["contemporaneousBasePositiveRate"] = base_positive
    return episodes


def leadership_scan(asset_rows: list[dict[str, Any]], market_history: list[dict[str, Any]], horizon_hours: int = 4) -> dict[str, Any]:
    """Discovery-only scan: does an asset's 1h sign precede BTC's non-overlapping forward sign?"""
    market = hourly_points(market_history)
    btc_by_hour = {
        datetime.fromisoformat(point["capturedAt"]).replace(minute=0, second=0, microsecond=0): _number(point.get("btcPrice"))
        for point in market
    }
    grouped: dict[str, dict[datetime, dict[str, Any]]] = defaultdict(dict)
    for row in asset_rows:
        stamp = datetime.fromisoformat(row["capturedAt"]).replace(minute=0, second=0, microsecond=0)
        grouped[str(row["coin"])][stamp] = row
    results=[]
    for coin,hour_rows in grouped.items():
        observations=[]; last_used: datetime | None=None
        for stamp,row in sorted(hour_rows.items()):
            if last_used is not None and (stamp-last_used).total_seconds()/3600<horizon_hours:
                continue
            start_price=btc_by_hour.get(stamp); future_price=btc_by_hour.get(stamp + timedelta(hours=horizon_hours))
            signal=_number(row.get("change1h"))
            if start_price and future_price and signal is not None and signal != 0:
                observations.append((signal>0,future_price>start_price)); last_used=stamp
        if len(observations)<8:
            continue
        correct=sum(signal==target for signal,target in observations); accuracy=correct/len(observations)
        positive_rate=sum(target for _,target in observations)/len(observations)
        baseline=max(positive_rate,1-positive_rate)
        sample=next(iter(hour_rows.values()))
        n=len(observations)
        p_value=sum(comb(n,k)*(baseline**k)*((1-baseline)**(n-k)) for k in range(correct,n+1))
        results.append({"coin":coin,"symbol":sample.get("symbol"),"samples":n,"accuracy":accuracy,"baseRateAccuracy":baseline,"lift":accuracy-baseline,"rawPValue":p_value})
    ranked_p=sorted(enumerate(results),key=lambda pair:pair[1]["rawPValue"]); running=1.0
    for reverse_rank,(index,item) in enumerate(reversed(ranked_p),1):
        rank=len(results)-reverse_rank+1; running=min(running,item["rawPValue"]*len(results)/rank); results[index]["fdrQValue"]=min(1.0,running); results[index]["survivesFdr10"]=running<=.10
    results.sort(key=lambda item:(item["survivesFdr10"],item["lift"],item["samples"]),reverse=True)
    return {"horizonHours":horizon_hours,"testedAssets":len(results),"fdrMethod":"Benjamini-Hochberg","fdrThreshold":.10,"survivingAssets":sum(item["survivesFdr10"] for item in results),"leaders":results[:12],"status":"discovery_only","multiplicityWarning":"Many assets are screened. Raw leaders are not evidence unless they survive false-discovery control, chronological holdout, and prospective confirmation."}

from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any

from .market_internals import load_feature_history
from .market_state import breadth_counts, classify_market, deduplicate_near_runs, independent_episode_table, leadership_scan, slope_pp, stratified_asset_sample
from .metric_integrity import load_metric_integrity_summary
from .trend_model import build_market_outlook


def _median(values: list[float]) -> float | None:
    return median(values) if values else None


def _percent_positive(values: list[float]) -> float | None:
    return 100 * sum(value > 0 for value in values) / len(values) if values else None


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _annotate_context_freshness(context: dict[str,Any], captured_at: str) -> dict[str,Any]:
    captured=datetime.fromisoformat(captured_at)
    freshness={}
    for name in ("btc","sp500","vix","us10y"):
        item=context.get(name) or {}; observed=item.get("observed_at")
        if not observed:
            freshness[name]={"observedAt":None,"ageHours":None,"contemporaneous":False}
            continue
        try:
            timestamp=datetime.fromisoformat(str(observed).replace("Z","+00:00"))
            if timestamp.tzinfo is None: timestamp=timestamp.replace(tzinfo=timezone.utc)
            age=max(0,(captured-timestamp.astimezone(timezone.utc)).total_seconds()/3600)
            freshness[name]={"observedAt":observed,"ageHours":round(age,1),"contemporaneous":age<=48}
        except ValueError:
            freshness[name]={"observedAt":observed,"ageHours":None,"contemporaneous":False}
    context["freshness"]={"assets":freshness,"macroSynchronized":all(freshness[name]["contemporaneous"] for name in ("sp500","vix","us10y")),"policy":"External macro is context-only and excluded from model evidence when older than 48 hours."}
    return context


def _state(breadth_24h: float | None, breadth_7d: float | None) -> str:
    if breadth_24h is None or breadth_7d is None:
        return "unknown"
    if breadth_7d >= 65 and breadth_24h >= 55:
        return "expansion"
    if breadth_7d >= 65 and breadth_24h < 40:
        return "cooling"
    if breadth_7d < 40 and breadth_24h < 45:
        return "contraction"
    if breadth_7d < 65 and breadth_24h >= 55:
        return "recovery"
    return "mixed"


def _explanation(state: str, point: dict[str, Any]) -> tuple[str, list[str], list[str]]:
    b1, b24, b7 = point.get("breadth1h"), point.get("breadth24h"), point.get("breadth7d")
    volume = point.get("volumeBreadth")
    messages = {
        "expansion": "Participation is broad across short and weekly horizons. The major trend remains constructive.",
        "cooling": "Weekly strength remains broad, but short-term participation has broken down. This is a retracement until weekly breadth also deteriorates.",
        "contraction": "Weakness is broad across both daily and weekly horizons. The major trend is defensive.",
        "recovery": "Short-term participation is rebuilding before weekly breadth has fully recovered.",
        "mixed": "The horizons disagree. The system does not have enough alignment to declare a clean major trend.",
        "unknown": "The latest snapshot is incomplete, so no regime is assigned.",
    }
    confirms, invalidates = [], []
    if state == "cooling":
        confirms = ["24h breadth remains below 40%", "7d breadth falls below 65%", "Volume participation continues to contract"]
        invalidates = ["24h breadth recovers above 55%", "1h breadth stabilizes with improving volume participation"]
    elif state == "expansion":
        confirms = ["24h breadth stays above 55%", "Volume breadth remains broad", "BTC trend remains constructive"]
        invalidates = ["24h breadth falls below 40%", "Weekly breadth rolls below 65%"]
    elif state == "contraction":
        confirms = ["Weekly breadth remains below 40%", "Recovery attempts lack volume participation"]
        invalidates = ["24h breadth recovers above 55%", "Weekly breadth begins a sustained recovery"]
    else:
        confirms = ["Short and weekly breadth move into the same regime", "Volume participation confirms the breadth move"]
        invalidates = ["The horizons continue to diverge"]
    if volume is None:
        confirms.append("Volume-breadth baseline is still collecting")
    return messages[state], confirms, invalidates


def build_major_trend(database: str | Path, project_root: str | Path) -> dict[str, Any]:
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    runs = connection.execute(
        "SELECT id,captured_at,coingecko_count,hyperliquid_count,matched_count FROM snapshot_runs "
        "WHERE matched_count>0 ORDER BY id DESC LIMIT 720"
    ).fetchall()[::-1]
    run_ids = [row["id"] for row in runs]
    if not runs:
        connection.close()
        return {"status": "waiting", "history": [], "research": {}, "assets": []}

    placeholders = ",".join("?" for _ in run_ids)
    extremes = connection.execute(
        f"SELECT run_id,coin,symbol,change_1h,change_24h,change_7d,total_volume,"
        f"hl_day_notional_volume,hl_open_interest,hl_funding,hl_premium,market_cap_rank "
        f"FROM extremes WHERE run_id IN ({placeholders})", run_ids
    ).fetchall()
    by_run: dict[int, list[sqlite3.Row]] = defaultdict(list)
    for row in extremes:
        by_run[row["run_id"]].append(row)
    context_prices = {
        row["run_id"]: _finite(row["btc_price"])
        for row in connection.execute(
            f"SELECT run_id,btc_price FROM market_context WHERE run_id IN ({placeholders})", run_ids
        ).fetchall()
    }

    histories: list[dict[str, Any]] = []
    rolling_volumes: dict[str, list[float]] = defaultdict(list)
    for run in runs:
        rows = by_run[run["id"]]
        changes = {key: [v for row in rows if (v := _finite(row[key])) is not None] for key in ("change_1h", "change_24h", "change_7d")}
        volume_flags = []
        for row in rows:
            value = _finite(row["hl_day_notional_volume"])
            baseline = rolling_volumes.get(row["coin"], [])
            if value is not None and len(baseline) >= 12:
                volume_flags.append(value >= median(baseline))
            if value is not None and value > 0:
                rolling_volumes[row["coin"]].append(value)
        point = {
            "runId": run["id"], "capturedAt": run["captured_at"], "assets": len(rows),
            "breadth1h": _percent_positive(changes["change_1h"]),
            "breadth24h": _percent_positive(changes["change_24h"]),
            "breadth7d": _percent_positive(changes["change_7d"]),
            "median1h": _median(changes["change_1h"]), "median24h": _median(changes["change_24h"]),
            "median7d": _median(changes["change_7d"]),
            "volumeBreadth": 100 * sum(volume_flags) / len(volume_flags) if volume_flags else None,
            "btcPrice": context_prices.get(run["id"]),
        }
        point["state"] = _state(point["breadth24h"], point["breadth7d"])
        histories.append(point)

    internals = load_feature_history(database)
    using_internals = bool(internals)
    if using_internals:
        histories = []
        for row in internals:
            volume_sources=[row.get(key) for key in ("cgVolumeBreadth","binanceVolumeBreadth","hlVolumeBreadth") if row.get(key) is not None]
            point={**row,"runId":row["runId"],"assets":row.get("universeCount",0),"volumeBreadth":sum(volume_sources)/len(volume_sources) if volume_sources else None}
            point["state"]=_state(point.get("breadth24h"),point.get("breadth7d")); histories.append(point)
        context_rows=connection.execute("SELECT i.id,m.raw_json FROM internals_runs i JOIN market_context m ON i.legacy_run_id=m.run_id").fetchall()
        context_by_run={row["id"]:json.loads(row["raw_json"]) for row in context_rows if row["raw_json"]}
        for point in histories:
            raw=context_by_run.get(point["runId"])
            if raw:
                point["macroContext"]=_annotate_context_freshness(raw,point["capturedAt"])
    histories,deduplicated_runs=deduplicate_near_runs(histories)

    latest = histories[-1]
    if using_internals:
        context_row = connection.execute("SELECT m.raw_json FROM market_context m JOIN internals_runs i ON i.legacy_run_id=m.run_id WHERE i.id=?",(latest["runId"],)).fetchone()
    else:
        context_row = connection.execute("SELECT raw_json FROM market_context WHERE run_id=?", (latest["runId"],)).fetchone()
    context = json.loads(context_row[0]) if context_row and context_row[0] else {}
    context=_annotate_context_freshness(context,latest["capturedAt"])
    recent = histories[-25:]
    latest_time=datetime.fromisoformat(latest["capturedAt"])
    prior = next((point for point in reversed(histories[:-1]) if 5.5<=(latest_time-datetime.fromisoformat(point["capturedAt"])).total_seconds()/3600<=6.5),None)
    velocity = {key: slope_pp(histories, key) for key in ("breadth1h", "breadth24h", "breadth7d")}
    state = latest["state"]
    metric_integrity=load_metric_integrity_summary(database)
    market_state=classify_market(latest,velocity,context)
    explanation=market_state["summary"]
    confirms=[f"{key}: {'agrees' if value else 'does not agree'}" for key,value in market_state["confirmationChecks"].items() if value is not None]
    invalidates=["The structural label changes only when 7d breadth level or slope crosses its published boundary.","No directional forecast is active until independent prospective lift is demonstrated."]
    completeness_fields=("breadth1h","breadth24h","breadth7d","top50Breadth24h","cgVolumeBreadth","binanceVolumeBreadth","hlVolumeBreadth","oiIncreasingBreadth")
    descriptive_completeness=round(100*sum(latest.get(key) is not None for key in completeness_fields)/len(completeness_fields))

    assets = []
    if using_internals:
        latest_rows=connection.execute("SELECT * FROM internals_assets WHERE run_id=? ORDER BY universe_rank",(latest["runId"],)).fetchall()
        for row in latest_rows:
            assets.append({"coin":row["cg_id"],"symbol":row["symbol"],"name":row["name"],"universeRank":row["universe_rank"],"marketCapRank":row["market_cap_rank"],"change1h":row["change_1h"],"change24h":row["change_24h"],"change7d":row["change_7d"],"volume":row["hl_volume"],"cgVolume":row["cg_volume"],"binanceVolume":row["binance_quote_volume"],"funding":row["hl_funding"],"premium":row["hl_premium"],"hasBinance":row["binance_symbol"] is not None,"hasHyperliquid":row["hl_coin"] is not None})
    else:
        latest_rows = by_run[latest["runId"]]
        for row in latest_rows:
            assets.append({"coin": row["coin"], "symbol": row["symbol"], "marketCapRank": row["market_cap_rank"],"change1h": _finite(row["change_1h"]), "change24h": _finite(row["change_24h"]),"change7d": _finite(row["change_7d"]), "volume": _finite(row["hl_day_notional_volume"]),"funding": _finite(row["hl_funding"]), "premium": _finite(row["hl_premium"])})
    assets.sort(key=lambda item: item["change24h"] if item["change24h"] is not None else -999, reverse=True)
    counts=breadth_counts(assets)
    latest["breadthCounts"]=counts
    asset_strata=stratified_asset_sample(assets)
    leadership_rows=[]
    if using_internals:
        leadership_rows=[dict(row) for row in connection.execute("SELECT cg_id coin,symbol,captured_at capturedAt,change_1h change1h FROM internals_assets ORDER BY run_id,universe_rank").fetchall()]
    leadership=leadership_scan(leadership_rows,histories) if leadership_rows else {"status":"unavailable","leaders":[],"testedAssets":0}

    # A threshold flicker is not a new market event. Count a transition only
    # after the new state persists for three observations and at least six
    # observations have passed since the last accepted transition.
    transitions, last_transition = 0, -6
    accepted_state = histories[0]["state"]
    for index in range(2, len(histories)):
        candidate = histories[index]["state"]
        persistent = histories[index - 1]["state"] == candidate == histories[index - 2]["state"]
        if candidate != accepted_state and persistent and index - last_transition >= 6:
            transitions += 1
            accepted_state, last_transition = candidate, index
    state_counts = {name: sum(point["state"] == name for point in histories) for name in ("expansion", "cooling", "contraction", "recovery", "mixed")}
    dominant_share = max(state_counts.values()) / len(histories)
    prospective_hours = (datetime.fromisoformat(histories[-1]["capturedAt"]) - datetime.fromisoformat(histories[0]["capturedAt"])).total_seconds() / 3600
    observed_hour_buckets={datetime.fromisoformat(point["capturedAt"]).replace(minute=0,second=0,microsecond=0).isoformat() for point in histories}
    clean_prospective_hours=len(observed_hour_buckets)
    collection_gaps=[]
    for before,after in zip(histories,histories[1:]):
        gap=(datetime.fromisoformat(after["capturedAt"])-datetime.fromisoformat(before["capturedAt"])).total_seconds()/3600
        if gap>.5:
            collection_gaps.append({"startedAt":before["capturedAt"],"endedAt":after["capturedAt"],"hours":round(gap,2),"policy":"Outcomes whose required observation falls inside this interval are censored, never inferred."})

    episodes = []
    previous_state, last_episode = histories[0]["state"], -6
    candidate_indices = [0]
    for index in range(2, len(histories)):
        candidate = histories[index]["state"]
        if candidate == previous_state or histories[index - 1]["state"] != candidate or histories[index - 2]["state"] != candidate or index - last_episode < 6:
            continue
        previous_state, last_episode = candidate, index
        candidate_indices.append(index - 2)
    for index in candidate_indices:
        point = histories[index]
        start = datetime.fromisoformat(point["capturedAt"])
        future = next((candidate for candidate in histories[index + 1:]
                       if 23 <= (datetime.fromisoformat(candidate["capturedAt"]) - start).total_seconds() / 3600 <= 27
                       and candidate.get("btcPrice") is not None), None)
        forward = None
        if future and point.get("btcPrice"):
            forward = future["btcPrice"] / point["btcPrice"] - 1
        age=(datetime.fromisoformat(histories[-1]["capturedAt"])-start).total_seconds()/3600
        outcome_status="matured" if forward is not None else "censored" if age>27 else "pending"
        episodes.append({"state": point["state"], "startedAt": point["capturedAt"], "forward24h": forward,"outcomeStatus":outcome_status})
    hypotheses = []
    for name, expected in (("expansion", 1), ("cooling", -1), ("contraction", -1), ("recovery", 1)):
        values = [episode["forward24h"] for episode in episodes if episode["state"] == name and episode["forward24h"] is not None]
        hits = sum(value * expected > 0 for value in values)
        hit_rate = hits / len(values) if values else None
        contradicted = len(values) >= 3 and hits == 0
        hypotheses.append({
            "state": name, "expectation": "BTC positive after 24h" if expected > 0 else "BTC negative after 24h",
            "completedEpisodes": len(values), "pendingEpisodes": sum(episode["state"] == name and episode["outcomeStatus"]=="pending" for episode in episodes),
            "censoredEpisodes":sum(episode["state"]==name and episode["outcomeStatus"]=="censored" for episode in episodes),
            "hitRate": hit_rate, "averageForward24h": sum(values) / len(values) if values else None,
            "status": "suspended" if contradicted else "supported" if len(values) >= 20 and hit_rate is not None and hit_rate >= .6 else "rejected" if len(values) >= 20 and hit_rate is not None and hit_rate < .5 else "collecting",
            "operationalUse": "suspended_but_preserved" if contradicted else "research_only",
            "reason": "Zero correct outcomes in the first three matured episodes; retained as a frozen legacy hypothesis but removed from operational interpretation." if contradicted else "Insufficient independent evidence for operational use.",
        })

    composite_episodes=independent_episode_table(histories)

    study_path = Path(project_root) / "outputs" / "research" / "top300_multisource" / "report.json"
    study = json.loads(study_path.read_text(encoding="utf-8")) if study_path.exists() else None
    strongest = (study or {}).get("strongestUnivariateRelationships", [])[:8]
    blockers = []
    if prospective_hours < 24 * 90:
        blockers.append({"title": "Too little clean forward history", "detail": f"{prospective_hours / 24:.0f} days collected; multiple independent market cycles are still required.", "action": "Continue point-in-time collection without changing definitions."})
    if transitions < 20:
        blockers.append({"title": "Too few independent regime changes", "detail": f"Only {transitions} observed state changes are available, and adjacent hourly readings are not independent tests.", "action": "Judge the thesis by completed transitions, not raw snapshot count."})
    if dominant_share > .6:
        dominant = max(state_counts, key=state_counts.get)
        blockers.append({"title": "Regime imbalance", "detail": f"{dominant_share:.0%} of observations are {dominant}; success in one environment may not generalize.", "action": "Require evidence from expansion, contraction, and sideways periods."})
    if latest["volumeBreadth"] is None:
        blockers.append({"title": "Volume baseline incomplete", "detail": "Not enough per-asset observations exist to calculate comparable volume participation.", "action": "Keep collecting volume without substituting raw absolute volume."})
    if metric_integrity["status"]!="passed":
        detail=(f"{metric_integrity['auditedBoundaries']} of {metric_integrity['requiredBoundaries']} independent hourly boundaries audited" if metric_integrity["status"]=="collecting" else f"{metric_integrity['failedBoundaries']} audited boundaries failed reproducibility checks")
        blockers.append({"title":"Metric integrity not yet proven","detail":detail+"; weighted and source-volume features remain research-quarantined.","action":"Complete the frozen reproducibility audit before interpreting or registering volume-derived patterns."})
    if len({point["assets"] for point in recent}) > 8:
        blockers.append({"title": "Universe coverage is changing", "detail": "The matched asset count has varied materially, which can move breadth without a market move.", "action": "Display coverage and migrate the primary research universe to point-in-time top 200 membership."})
    if collection_gaps:
        missing=sum(item["hours"] for item in collection_gaps)
        blockers.append({"title":"Collection outage recorded","detail":f"{len(collection_gaps)} collection gap(s), totaling approximately {missing:.1f} hours, are preserved in the prospective record.","action":"Do not backfill point-in-time observations; censor affected outcomes and continue clean collection."})

    outlook=build_market_outlook(project_root,latest,histories,metric_integrity)
    connection.close()
    return {
        "status": "live", "latest": latest, "velocity6h": velocity,
        "descriptiveCompleteness":{"score":descriptive_completeness,"meaning":"availability of required descriptive inputs; not predictive confidence or forecast skill"},
        "marketState":market_state,
        "summary": explanation, "confirmation": confirms, "invalidation": invalidates,
        "history": histories[-336:], "marketContext": context, "assets": assets,"assetStrata":asset_strata,
        "metricIntegrity":metric_integrity,
        "outlook":outlook,
        "sources":{"universe":"point_in_time_top_200" if using_internals else "legacy_exchange_matched","binanceCoverage":latest.get("binanceCoverage"),"hyperliquidCoverage":latest.get("hyperliquidCoverage")},
        "research": {
            "prospectiveDays": round(clean_prospective_hours / 24, 1), "calendarSpanDays":round(prospective_hours/24,1),"collectionCoverage":round(clean_prospective_hours/max(1,prospective_hours+1)*100,1),"collectionGaps":collection_gaps,"transitions": transitions,
            "deduplicatedNearRuns":deduplicated_runs,
            "stateCounts": state_counts, "blockers": blockers, "hypotheses": hypotheses,
            "legacyRegimeContract":{"version":"legacy-breadth-state-v1","formula":{"expansion":"7d>=65 and 24h>=55","cooling":"7d>=65 and 24h<40","contraction":"7d<40 and 24h<45","recovery":"7d<65 and 24h>=55","mixed":"otherwise"},"status":"descriptive_only","directionalUse":"suspended"},
            "hierarchicalStateContract":market_state["formula"],"independentEpisodes":composite_episodes,
            "leadership":leadership,
            "historicalStudy": {"available": study is not None, "days": (study or {}).get("days"), "sample": (study or {}).get("sample"), "strongestRelationships": strongest,
                                "limitations": (study or {}).get("limitations", [])},
            "verdict": "discovery_only" if blockers else "forward_evidence_building", "outlook":outlook,
            "metricIntegrity":metric_integrity,
        },
    }

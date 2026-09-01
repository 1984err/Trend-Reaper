from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any

from .market_internals import load_feature_history, load_source_inventory
from .market_state import breadth_counts, classify_market, deduplicate_near_runs, slope_pp, stratified_asset_sample
from .metric_integrity import load_metric_integrity_summary
from .research_archive import ACTIVE_CONTRACT_VERSION, archive_summary
from .extreme_turning_points import extreme_research_summary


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
        }
        point["state"] = _state(point["breadth24h"], point["breadth7d"])
        histories.append(point)

    all_internals = load_feature_history(database)
    current_calculation_version = all_internals[-1].get("calculationVersion") if all_internals else None
    internals = [row for row in all_internals if row.get("calculationVersion") == current_calculation_version]
    archived_contract_counts: dict[str, int] = {}
    for row in all_internals:
        version = str(row.get("calculationVersion") or "unknown")
        if version != current_calculation_version:
            archived_contract_counts[version] = archived_contract_counts.get(version, 0) + 1
    using_internals = bool(internals)
    if using_internals:
        histories = []
        for row in internals:
            volume_sources=[row.get(key) for key in ("cgVolumeBreadth","binanceVolumeBreadth","hlVolumeBreadth") if row.get(key) is not None]
            point={key:value for key,value in row.items() if key not in {"loserToWinnerShare","winnerToLoserShare"}}
            point.update({"runId":row["runId"],"assets":row.get("universeCount",0),"volumeBreadth":sum(volume_sources)/len(volume_sources) if volume_sources else None})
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
    latest_time=datetime.fromisoformat(latest["capturedAt"])
    velocity = {key: slope_pp(histories, key) for key in ("breadth1h", "breadth24h", "breadth7d")}
    metric_integrity=load_metric_integrity_summary(database)
    source_inventory=load_source_inventory(database,latest["runId"] if using_internals else None) if using_internals else {"status":"legacy","sources":{},"fields":[],"summary":{}}
    market_state=classify_market(latest,velocity,context)
    explanation=market_state["summary"]
    confirms=[market_state["confirmationText"]]
    participation=market_state.get("participation",{})
    for key in ("volume","openInterest"):
        item=participation.get(key) or {}
        if item.get("state"):
            confirms.append(f"{key}: {item['state']} participation (context only, not directional confirmation)")
    invalidates=["The structural label changes only when 7d breadth level or slope crosses its published boundary.","No directional forecast is active until independent prospective lift is demonstrated."]
    completeness_fields=("breadth1h","breadth24h","breadth7d","top50Breadth24h","cgVolumeBreadth","binanceVolumeBreadth","hlVolumeBreadth","oiIncreasingBreadth")
    descriptive_completeness=round(100*sum(latest.get(key) is not None for key in completeness_fields)/len(completeness_fields))

    assets = []
    if using_internals:
        latest_rows=connection.execute("SELECT * FROM internals_assets WHERE run_id=? ORDER BY universe_rank",(latest["runId"],)).fetchall()
        for row in latest_rows:
            assets.append({"coin":row["cg_id"],"symbol":row["symbol"],"name":row["name"],"universeRank":row["universe_rank"],"marketCapRank":row["market_cap_rank"],"change1h":row["change_1h"],"change24h":row["change_24h"],"change7d":row["change_7d"],"volume":row["hl_volume"],"cgVolume":row["cg_volume"],"binanceVolume":row["binance_quote_volume"],"funding":row["hl_funding"],"premium":row["hl_premium"],"hasBinance":row["binance_symbol"] is not None,"hasHyperliquid":row["hl_coin"] is not None,"sourceCoverage":{"coingecko":"available","binance":"available" if row["binance_symbol"] is not None else "unmatched_not_zero","hyperliquid":"available" if row["hl_coin"] is not None else "unmatched_not_zero"}})
    else:
        latest_rows = by_run[latest["runId"]]
        for row in latest_rows:
            assets.append({"coin": row["coin"], "symbol": row["symbol"], "marketCapRank": row["market_cap_rank"],"change1h": _finite(row["change_1h"]), "change24h": _finite(row["change_24h"]),"change7d": _finite(row["change_7d"]), "volume": _finite(row["hl_day_notional_volume"]),"funding": _finite(row["hl_funding"]), "premium": _finite(row["hl_premium"])})
    assets.sort(key=lambda item: item["change24h"] if item["change24h"] is not None else -999, reverse=True)
    counts=breadth_counts(assets)
    latest["signBreadthCounts"]=counts
    asset_strata=stratified_asset_sample(assets)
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
    bucket_times=sorted(datetime.fromisoformat(value) for value in observed_hour_buckets)
    expected_hour_buckets=int((bucket_times[-1]-bucket_times[0]).total_seconds()//3600)+1 if bucket_times else 0
    collection_gaps=[]
    for before,after in zip(histories,histories[1:]):
        gap=(datetime.fromisoformat(after["capturedAt"])-datetime.fromisoformat(before["capturedAt"])).total_seconds()/3600
        if gap>.5:
            collection_gaps.append({"startedAt":before["capturedAt"],"endedAt":after["capturedAt"],"hours":round(gap,2),"policy":"Outcomes whose required observation falls inside this interval are censored, never inferred."})

    extreme_research=extreme_research_summary(database)
    blockers = []
    if extreme_research.get("status") != "live":
        blockers.append({
            "title": "Corrected extreme-list study is waiting for its first clean run",
            "detail": "The sign-based study is archived. A new point-in-time top-300 snapshot must establish the top/bottom-30 membership ledger.",
            "action": "Allow the next scheduled collection to create the prospective boundary. Do not reconstruct top-300 labels from old top-200 rows.",
        })
    else:
        blockers.append({
            "title": "Pre-turning-point feature study is intentionally not active",
            "detail": "Ranked membership, extreme exits, opposite-tail confirmations and relapses are recorded under the active contract and accompanied by deterministic replay audits. The old sign-crossing feature scores cannot be reused.",
            "action": "Accumulate clean extreme episodes, then attach features to the exit time and compare confirmed, relapsed and still-pending attempts.",
        })
    if metric_integrity["status"]!="passed":
        detail=(f"{metric_integrity['auditedBoundaries']} of {metric_integrity['requiredBoundaries']} independent hourly boundaries audited" if metric_integrity["status"]=="collecting" else f"{metric_integrity['failedBoundaries']} audited boundaries failed reproducibility checks")
        blockers.append({"title":"Metric integrity not yet proven","detail":detail+"; weighted and source-volume features remain research-quarantined.","action":"Continue the frozen reproducibility audit without using quarantined metrics for transition research."})
    prospective_start=extreme_research.get("prospectiveStartAt")
    prospective_gaps=[item for item in collection_gaps if prospective_start and item["endedAt"]>=prospective_start]
    if prospective_gaps:
        missing=sum(item["hours"] for item in prospective_gaps)
        blockers.append({"title":"Prospective collection outage recorded","detail":f"{len(prospective_gaps)} prospective gap(s), totaling approximately {missing:.1f} hours, were recorded after the corrected boundary.","action":"The extreme ledger censors affected episodes and never infers an unobserved list exit or opposite-tail entry."})

    legacy_archive=archive_summary(project_root)
    active_transition_research={
        "contractVersion":ACTIVE_CONTRACT_VERSION,
        "status":"collecting_ranked_extreme_transitions" if extreme_research.get("status")=="live" else "waiting_for_first_ranked_snapshot",
        "phase":4,
        "primaryEvent":"loser_extreme_exit_then_winner_extreme_confirmation",
        "requiredParallelEvent":"winner_extreme_exit_then_loser_extreme_confirmation",
        "horizons":["24h","7d"],
        "stateHistoryAvailable":extreme_research.get("status")=="live",
        "eventEvidenceAvailable":extreme_research.get("status")=="live",
        "featureEvidenceAvailable":False,
        "precursorSearchAvailable":False,
        "validationGateAvailable":False,
        "patternEvidenceAvailable":False,
        "reason":"The corrected outcome ledger is active; feature discovery remains off until it can be anchored to extreme-list exits rather than zero-sign crossings.",
        "nextRequiredBuild":"collect ranked extreme exits and outcomes, then build exit-anchored case/control features",
        "extremeResearch":extreme_research,
    }
    connection.close()
    return {
        "status": "live", "latest": latest, "velocity6h": velocity,
        "descriptiveCompleteness":{"score":descriptive_completeness,"meaning":"availability of required descriptive inputs; not predictive confidence or forecast skill"},
        "marketState":market_state,
        "summary": explanation, "confirmation": confirms, "invalidation": invalidates,
        "history": histories[-336:], "marketContext": context, "assets": assets,"assetStrata":asset_strata,
        "metricIntegrity":metric_integrity,
        "legacyResearchArchive":legacy_archive,
        "sources":{"universe":"point_in_time_coingecko_top_300_market_cap_with_50k_volume_floor" if using_internals else "legacy_exchange_matched","calculationVersion":current_calculation_version,"archivedContractCounts":archived_contract_counts,"binanceCoverage":latest.get("binanceCoverage"),"hyperliquidCoverage":latest.get("hyperliquidCoverage"),"inventory":source_inventory},
        "research": {
            "prospectiveDays": round(clean_prospective_hours / 24, 1), "calendarSpanDays":round(prospective_hours/24,1),"collectionCoverage":round(100*clean_prospective_hours/max(1,expected_hour_buckets),1),"collectionCoverageObservedHours":clean_prospective_hours,"collectionCoverageExpectedHours":expected_hour_buckets,"collectionCoverageDefinition":"observed UTC hour buckets divided by inclusive UTC hour buckets between the first and latest active observations","collectionGaps":collection_gaps,
            "activeContract":{"contractVersion":ACTIVE_CONTRACT_VERSION,"calculationVersion":current_calculation_version,"startedAt":extreme_research.get("prospectiveStartAt"),"prospectiveStartRunId":extreme_research.get("prospectiveStartRunId"),"status":active_transition_research["status"],"reason":active_transition_research["reason"],"archivedCalculationCounts":archived_contract_counts},
            "activeTransitionResearch":active_transition_research,
            "extremeResearch":extreme_research,
            "deduplicatedNearRuns":deduplicated_runs,
            "legacyDescriptiveStateSummary":{"stateCounts":state_counts,"rawStateChanges":transitions,"dominantStateShare":dominant_share,"status":"display_context_only_not_active_evidence"},
            "blockers": blockers,
            "verdict": active_transition_research["status"],
            "legacyArchive":legacy_archive,
            "metricIntegrity":metric_integrity,
        },
    }

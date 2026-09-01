from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any


from .market_internals import CALCULATION_VERSION
AUDIT_SCHEMA = """
CREATE TABLE IF NOT EXISTS metric_integrity_audits(
 run_id INTEGER PRIMARY KEY, audited_at TEXT NOT NULL,
 calculation_version TEXT NOT NULL, status TEXT NOT NULL,
 max_difference_pp REAL, details_json TEXT NOT NULL
);
"""
AUDITED_METRICS = (
    "marketCapWeightedBreadth24h",
    "volumeWeightedBreadth24h",
    "cgVolumeBreadth",
    "binanceVolumeBreadth",
    "hlVolumeBreadth",
)


def _number(value: Any) -> float | None:
    try:
        result=float(value)
        return result if math.isfinite(result) else None
    except (TypeError,ValueError):
        return None


def _pct(flags: list[bool]) -> float | None:
    return 100*sum(flags)/len(flags) if flags else None


def _weighted(records: list[sqlite3.Row], weight: str) -> tuple[float | None,int]:
    eligible=[row for row in records if _number(row[weight]) is not None and _number(row["change_24h"]) is not None]
    denominator=sum(float(row[weight]) for row in eligible)
    numerator=sum(float(row[weight]) for row in eligible if float(row["change_24h"])>0)
    return (100*numerator/denominator if denominator else None,len(eligible))


def _recompute(records: list[sqlite3.Row], history: dict[str,deque[sqlite3.Row]]) -> tuple[dict[str,float | None],dict[str,int]]:
    cap,cap_count=_weighted(records,"market_cap"); volume,volume_count=_weighted(records,"cg_volume")
    flags={"cg_volume":[],"binance_quote_volume":[],"hl_volume":[]}
    for row in records:
        prior=history[row["cg_id"]]
        for field in flags:
            current=_number(row[field]); baseline=[value for item in prior if (value:=_number(item[field])) is not None and value>0]
            if current is not None and len(baseline)>=96:
                flags[field].append(current>median(baseline[-96:]))
    values={
        "marketCapWeightedBreadth24h":cap,"volumeWeightedBreadth24h":volume,
        "cgVolumeBreadth":_pct(flags["cg_volume"]),"binanceVolumeBreadth":_pct(flags["binance_quote_volume"]),"hlVolumeBreadth":_pct(flags["hl_volume"]),
    }
    denominators={"marketCapWeightedBreadth24h":cap_count,"volumeWeightedBreadth24h":volume_count,"cgVolumeBreadth":len(flags["cg_volume"]),"binanceVolumeBreadth":len(flags["binance_quote_volume"]),"hlVolumeBreadth":len(flags["hl_volume"])}
    return values,denominators


def _difference(stored: Any,recomputed: Any) -> float | None:
    left,right=_number(stored),_number(recomputed)
    if left is None and right is None:
        return 0.0
    if left is None or right is None:
        return None
    return abs(left-right)


def _independent_audits(connection: sqlite3.Connection, required_boundaries: int) -> list[dict[str,Any]]:
    rows=connection.execute("SELECT a.*,s.captured_at FROM metric_integrity_audits a JOIN market_feature_snapshots s ON s.run_id=a.run_id WHERE a.calculation_version=? ORDER BY a.run_id",(CALCULATION_VERSION,)).fetchall()
    hourly={datetime.fromisoformat(row["captured_at"]).replace(minute=0,second=0,microsecond=0).isoformat():dict(row) for row in rows}
    return list(hourly.values())[-required_boundaries:][::-1]


def audit_metric_history(path: str | Path, required_boundaries: int = 20, tolerance_pp: float = .1) -> dict[str,Any]:
    connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row; connection.executescript(AUDIT_SCHEMA)
    snapshots=connection.execute("SELECT run_id,captured_at,raw_json,lineage_json,calculation_version FROM market_feature_snapshots ORDER BY run_id").fetchall()
    eligible=[row for row in snapshots if row["calculation_version"]==CALCULATION_VERSION and row["lineage_json"]]
    hourly={datetime.fromisoformat(row["captured_at"]).replace(minute=0,second=0,microsecond=0).isoformat():row for row in eligible}
    targets=list(hourly.values())[-required_boundaries:]; target_ids={row["run_id"] for row in targets}
    if target_ids:
        maximum=max(target_ids); assets=connection.execute("SELECT a.* FROM internals_assets a JOIN internals_runs r ON r.id=a.run_id WHERE a.run_id<=? AND r.calculation_version=? ORDER BY a.run_id,a.universe_rank",(maximum,CALCULATION_VERSION)).fetchall()
        grouped=defaultdict(list)
        for row in assets: grouped[row["run_id"]].append(row)
        history: dict[str,deque[sqlite3.Row]]=defaultdict(lambda:deque(maxlen=96))
        snapshots_by_id={row["run_id"]:row for row in targets}
        previous_target=None
        for run_id,records in grouped.items():
            if run_id in target_ids:
                snapshot=snapshots_by_id[run_id]; stored=json.loads(snapshot["raw_json"]); lineage=json.loads(snapshot["lineage_json"]); recomputed,denominators=_recompute(records,history)
                metric_results={}; failures=[]; numeric_differences=[]
                for metric in AUDITED_METRICS:
                    difference=_difference(stored.get(metric),recomputed.get(metric)); denominator_match=(lineage.get("denominators") or {}).get(metric)==denominators[metric]
                    passed=difference is not None and difference<=tolerance_pp and denominator_match
                    if difference is None: failures.append(f"{metric}: null/value mismatch")
                    elif difference>tolerance_pp: failures.append(f"{metric}: difference {difference:.6f}pp")
                    if not denominator_match: failures.append(f"{metric}: denominator mismatch")
                    if difference is not None: numeric_differences.append(difference)
                    metric_results[metric]={"stored":stored.get(metric),"recomputed":recomputed.get(metric),"differencePp":difference,"storedDenominator":(lineage.get("denominators") or {}).get(metric),"recomputedDenominator":denominators[metric],"passed":passed}
                sources=lineage.get("sources") or {}; source_lineage_complete=all((sources.get(name) or {}).get("observedAt") for name in ("coingecko","binance","hyperliquid"))
                membership_complete=bool((lineage.get("universe") or {}).get("membershipArchived")) and (lineage.get("universe") or {}).get("members")==len(records)
                if not source_lineage_complete: failures.append("source observation timestamps incomplete")
                if not membership_complete: failures.append("universe membership lineage incomplete")
                discontinuities=[]
                if previous_target is not None:
                    previous_stored,previous_lineage=previous_target
                    for metric in AUDITED_METRICS:
                        before,after=_number(previous_stored.get(metric)),_number(stored.get(metric)); prior_den=(previous_lineage.get("denominators") or {}).get(metric); current_den=denominators[metric]
                        if before is None and after is not None:
                            discontinuities.append(f"{metric}: source/baseline activated")
                        elif before is not None and after is not None and abs(after-before)>30 and prior_den and abs(current_den-prior_den)/prior_den>.1:
                            discontinuities.append(f"{metric}: >30pp move with >10% denominator change")
                        if prior_den and abs(current_den-prior_den)/prior_den>.2:
                            discontinuities.append(f"{metric}: denominator changed >20%")
                status="failed" if failures else "quarantined" if discontinuities else "passed"
                details={"capturedAt":snapshot["captured_at"],"metrics":metric_results,"failures":failures,"discontinuities":sorted(set(discontinuities)),"sourceLineageComplete":source_lineage_complete,"membershipComplete":membership_complete}
                connection.execute("INSERT OR REPLACE INTO metric_integrity_audits(run_id,audited_at,calculation_version,status,max_difference_pp,details_json) VALUES(?,?,?,?,?,?)",(run_id,datetime.now(timezone.utc).isoformat(),CALCULATION_VERSION,status,max(numeric_differences,default=None),json.dumps(details,separators=(",",":"),allow_nan=False)))
                previous_target=(stored,lineage)
            for row in records: history[row["cg_id"]].append(row)
    connection.commit()
    audited=_independent_audits(connection,required_boundaries)
    connection.close(); passed=sum(row["status"]=="passed" for row in audited); failed=sum(row["status"]=="failed" for row in audited); quarantined=sum(row["status"]=="quarantined" for row in audited)
    status="failed" if failed else "quarantined" if quarantined else "passed" if len(audited)>=required_boundaries and passed==required_boundaries else "collecting"
    latest=json.loads(audited[0]["details_json"]) if audited else {}
    return {"status":status,"calculationVersion":CALCULATION_VERSION,"requiredBoundaries":required_boundaries,"auditedBoundaries":len(audited),"passedBoundaries":passed,"failedBoundaries":failed,"quarantinedBoundaries":quarantined,"tolerancePp":tolerance_pp,"remainingBoundaries":max(0,required_boundaries-len(audited)),"latestFailures":latest.get("failures",[]),"latestDiscontinuities":latest.get("discontinuities",[])}


def load_metric_integrity_summary(path: str | Path, required_boundaries: int = 20) -> dict[str,Any]:
    connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row; connection.executescript(AUDIT_SCHEMA)
    rows=_independent_audits(connection,required_boundaries); connection.close()
    passed=sum(row["status"]=="passed" for row in rows); failed=sum(row["status"]=="failed" for row in rows); quarantined=sum(row["status"]=="quarantined" for row in rows)
    status="failed" if failed else "quarantined" if quarantined else "passed" if len(rows)>=required_boundaries and passed==required_boundaries else "collecting"
    latest=json.loads(rows[0]["details_json"]) if rows else {}
    return {"status":status,"calculationVersion":CALCULATION_VERSION,"requiredBoundaries":required_boundaries,"auditedBoundaries":len(rows),"passedBoundaries":passed,"failedBoundaries":failed,"quarantinedBoundaries":quarantined,"remainingBoundaries":max(0,required_boundaries-len(rows)),"tolerancePp":.1,"latestFailures":latest.get("failures",[]),"latestDiscontinuities":latest.get("discontinuities",[])}

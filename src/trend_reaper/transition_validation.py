from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from typing import Any

from .research_archive import ACTIVE_CONTRACT_VERSION
from .transition_discovery import (
    BLOCK_HOURS,
    DISCOVERY_VERSION,
    FEATURE_SPECS,
    MIN_RISK_SET_MEMBERS,
    _block_at,
    _case_percentile,
    _cluster_summary,
    _feature_members,
    _split_blocks,
)


VALIDATION_VERSION = "transition-validation-v1"
VALIDATION_ALPHA = 0.05
MIN_COHORT_EVENTS = 30
MIN_COHORT_BLOCKS = 6
MIN_VALIDATION_EFFECT = 0.02
MIN_VALIDATION_COVERAGE = 0.60
MAX_CASE_ASSET_SHARE = 0.15
MIN_STRATUM_EVENTS = 10
MIN_STRATUM_BLOCKS = 2


SCHEMA = """
CREATE TABLE IF NOT EXISTS transition_validation_contracts(
 contract_version TEXT PRIMARY KEY,
 validation_version TEXT NOT NULL,
 discovery_version TEXT NOT NULL,
 installed_at TEXT NOT NULL,
 last_refreshed_at TEXT NOT NULL,
 last_feature_run_id INTEGER NOT NULL,
 policy_json TEXT NOT NULL,
 status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS transition_validation_candidates(
 contract_version TEXT NOT NULL,
 validation_version TEXT NOT NULL,
 candidate_id TEXT NOT NULL,
 discovery_fingerprint TEXT NOT NULL,
 frozen_at TEXT NOT NULL,
 discovery_snapshot_json TEXT NOT NULL,
 status TEXT NOT NULL,
 reason TEXT NOT NULL,
 PRIMARY KEY(contract_version,candidate_id)
);
CREATE INDEX IF NOT EXISTS idx_transition_validation_candidate_status
 ON transition_validation_candidates(contract_version,status);
CREATE TABLE IF NOT EXISTS transition_validation_scores(
 contract_version TEXT NOT NULL,
 validation_version TEXT NOT NULL,
 candidate_id TEXT NOT NULL,
 event_id INTEGER NOT NULL,
 cohort TEXT NOT NULL CHECK(cohort IN ('historical_holdout','prospective')),
 block_at TEXT NOT NULL,
 case_cg_id TEXT NOT NULL,
 case_rank INTEGER NOT NULL,
 risk_set_members INTEGER NOT NULL,
 case_percentile REAL NOT NULL,
 centered_score REAL NOT NULL,
 PRIMARY KEY(contract_version,candidate_id,event_id,cohort)
);
CREATE INDEX IF NOT EXISTS idx_transition_validation_score_cohort
 ON transition_validation_scores(contract_version,candidate_id,cohort,block_at);
CREATE TABLE IF NOT EXISTS transition_validation_results(
 contract_version TEXT NOT NULL,
 validation_version TEXT NOT NULL,
 candidate_id TEXT NOT NULL,
 cohort TEXT NOT NULL CHECK(cohort IN ('historical_holdout','prospective')),
 eligible_events INTEGER NOT NULL,
 scored_events INTEGER NOT NULL,
 independent_blocks INTEGER NOT NULL,
 score REAL,
 ci_low REAL,
 ci_high REAL,
 p_value REAL,
 adjusted_alpha REAL NOT NULL,
 event_coverage REAL NOT NULL,
 largest_case_asset_share REAL,
 top50_events INTEGER NOT NULL,
 top50_score REAL,
 rest_events INTEGER NOT NULL,
 rest_score REAL,
 direction_stable INTEGER NOT NULL,
 passed INTEGER NOT NULL,
 status TEXT NOT NULL,
 reason TEXT NOT NULL,
 updated_at TEXT NOT NULL,
 PRIMARY KEY(contract_version,candidate_id,cohort)
);
"""


def _ensure_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA)
    connection.execute("PRAGMA optimize")


def _canonical_snapshot(row: sqlite3.Row) -> dict[str, Any]:
    fields = (
        "discovery_version", "candidate_id", "horizon", "direction", "lag_minutes", "feature_name",
        "feature_family", "research_role", "promotable", "discovery_events",
        "discovery_blocks", "discovery_score", "discovery_q", "selection_events",
        "selection_blocks", "selection_score", "event_coverage",
        "largest_case_asset_share", "effect_direction", "status",
    )
    return {field: row[field] for field in fields}


def _fingerprint(snapshot: dict[str, Any]) -> str:
    encoded = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _event_rows(
    connection: sqlite3.Connection,
    horizon: str,
    direction: str,
    lag: int,
    evidence_class: str,
    *,
    after: str | None = None,
) -> list[sqlite3.Row]:
    clauses = [
        "p.contract_version=?", "p.evidence_class=?", "p.horizon=?", "p.direction=?",
        "p.lag_minutes=?", "p.path_status='available'", "p.candidate_eligible=1",
    ]
    values: list[Any] = [ACTIVE_CONTRACT_VERSION, evidence_class, horizon, direction, lag]
    if after is not None:
        clauses.append("e.event_at>?")
        values.append(after)
    return connection.execute(
        f"""SELECT p.event_id,e.event_at FROM transition_event_feature_paths p
        JOIN token_transition_events e ON e.contract_version=p.contract_version AND e.id=p.event_id
        WHERE {' AND '.join(clauses)} ORDER BY e.event_at,p.event_id""",
        values,
    ).fetchall()


def _candidate_scores(
    connection: sqlite3.Connection,
    snapshot: dict[str, Any],
    cohort: str,
    frozen_at: str,
) -> tuple[list[dict[str, Any]], int]:
    horizon, direction, lag = snapshot["horizon"], snapshot["direction"], int(snapshot["lag_minutes"])
    spec = next((item for item in FEATURE_SPECS if item.name == snapshot["feature_name"]), None)
    if spec is None:
        raise RuntimeError(f"Frozen candidate uses unknown feature {snapshot['feature_name']}.")
    if cohort == "historical_holdout":
        rows = _event_rows(connection, horizon, direction, lag, "historical_reconstruction")
        folds, counts = _split_blocks(rows)
        included, evidence = ("holdout",), "historical_reconstruction"
        eligible_events = counts["holdout"]
    else:
        rows = _event_rows(connection, horizon, direction, lag, "prospective", after=frozen_at)
        folds = {int(row["event_id"]): "prospective" for row in rows}
        included, evidence = ("prospective",), "prospective"
        eligible_events = len(rows)
    members: list[sqlite3.Row] = []
    result: list[dict[str, Any]] = []
    current_event: int | None = None
    sign = 1.0 if direction == "loser_to_winner" else -1.0

    def finish() -> None:
        if not members:
            return
        case_indexes = [index for index, row in enumerate(members) if row["cg_id"] == row["case_cg_id"] and row["open_episode_id"] == row["case_episode_id"]]
        if len(case_indexes) != 1:
            raise RuntimeError(f"Validation event {members[0]['event_id']} does not contain exactly one case.")
        values: list[float] = []
        case_index = None
        case_rank = None
        for index, row in enumerate(members):
            value = spec.value(row, sign)
            if value is None:
                continue
            if index == case_indexes[0]:
                case_index = len(values)
                case_rank = int(row["universe_rank"])
            values.append(value)
        if case_index is None or case_rank is None or len(values) < MIN_RISK_SET_MEMBERS:
            return
        percentile = _case_percentile(values, case_index)
        if percentile is None:
            return
        result.append({
            "eventId": int(members[0]["event_id"]), "blockAt": _block_at(members[0]["event_at"]),
            "caseCgId": members[0]["case_cg_id"], "caseRank": case_rank,
            "riskSetMembers": len(values), "casePercentile": percentile, "score": percentile - 0.5,
        })

    for member in _feature_members(
        connection, horizon, direction, lag, folds,
        included_folds=included, evidence_class=evidence,
    ):
        event_id = int(member["event_id"])
        if current_event is not None and event_id != current_event:
            finish()
            members = []
        current_event = event_id
        members.append(member)
    finish()
    return result, eligible_events


def _stratum(scores: list[dict[str, Any]]) -> tuple[int, int, float | None]:
    if not scores:
        return 0, 0, None
    blocks = len({item["blockAt"] for item in scores})
    return len(scores), blocks, mean(item["score"] for item in scores)


def _evaluate_cohort(
    scores: list[dict[str, Any]], eligible_events: int, expected_sign: int, adjusted_alpha: float
) -> dict[str, Any]:
    stats = _cluster_summary(scores)
    asset_counts = Counter(item["caseCgId"] for item in scores)
    largest_share = max(asset_counts.values(), default=0) / len(scores) if scores else None
    top_count, top_blocks, top_score = _stratum([item for item in scores if item["caseRank"] <= 50])
    rest_count, rest_blocks, rest_score = _stratum([item for item in scores if item["caseRank"] > 50])
    top_ready = top_count >= MIN_STRATUM_EVENTS and top_blocks >= MIN_STRATUM_BLOCKS
    rest_ready = rest_count >= MIN_STRATUM_EVENTS and rest_blocks >= MIN_STRATUM_BLOCKS
    direction_stable = top_ready and rest_ready and expected_sign * (top_score or 0) >= 0 and expected_sign * (rest_score or 0) >= 0
    coverage = len(scores) / eligible_events if eligible_events else 0.0
    if stats["events"] < MIN_COHORT_EVENTS or stats["blocks"] < MIN_COHORT_BLOCKS:
        status, reason = "collecting", "The validation cohort has insufficient events or independent six-hour blocks."
    elif coverage < MIN_VALIDATION_COVERAGE:
        status, reason = "rejected", "Validation feature coverage fell below 60%."
    elif largest_share is not None and largest_share > MAX_CASE_ASSET_SHARE:
        status, reason = "rejected", "One asset supplied more than 15% of validation cases."
    elif stats["score"] is None or expected_sign * stats["score"] < MIN_VALIDATION_EFFECT:
        status, reason = "rejected", "The validation effect lost its frozen direction or minimum size."
    elif stats["p"] is None or stats["p"] > adjusted_alpha:
        status, reason = "rejected", "The validation effect did not clear the adjusted significance threshold."
    elif not direction_stable:
        status, reason = "collecting", "Top-50 and rank-51–200 stability requires adequate samples with the same direction."
    else:
        status, reason = "passed", "The cohort passed direction, effect, significance, coverage, concentration and rank-stratum checks."
    return {
        "eligibleEvents": eligible_events, "scoredEvents": stats["events"], "blocks": stats["blocks"],
        "score": stats["score"], "ciLow": stats["ciLow"], "ciHigh": stats["ciHigh"], "p": stats["p"],
        "adjustedAlpha": adjusted_alpha, "coverage": coverage, "largestCaseAssetShare": largest_share,
        "top50Events": top_count, "top50Score": top_score, "restEvents": rest_count, "restScore": rest_score,
        "directionStable": direction_stable, "passed": status == "passed", "status": status, "reason": reason,
    }


def install_or_refresh_transition_validation(path: str | Path) -> dict[str, Any]:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        _ensure_schema(connection)
        discovery = connection.execute(
            "SELECT * FROM transition_discovery_contracts WHERE contract_version=?", (ACTIVE_CONTRACT_VERSION,)
        ).fetchone()
        if discovery is None or discovery["discovery_version"] != DISCOVERY_VERSION:
            raise RuntimeError("Phase 7 requires the active Phase 6 discovery contract.")
        latest_run = connection.execute(
            "SELECT MAX(run_id) FROM transition_feature_runs WHERE contract_version=?", (ACTIVE_CONTRACT_VERSION,)
        ).fetchone()[0]
        if latest_run is None:
            raise RuntimeError("Phase 7 requires Phase 5 feature history.")
        now = datetime.now(timezone.utc).isoformat()
        policy = {
            "candidateGate": "Phase 6 status must equal provisional; its exact qualifying snapshot is fingerprinted and remains immutable while the exploratory row may continue updating.",
            "historicalCohort": "Only the Phase 6 chronological holdout is opened after candidate freeze.",
            "prospectiveCohort": "Only events strictly after candidate freeze are eligible.",
            "alpha": VALIDATION_ALPHA, "multiplicity": "Bonferroni across frozen candidates",
            "minimumEvents": MIN_COHORT_EVENTS, "minimumIndependentBlocks": MIN_COHORT_BLOCKS,
            "minimumEffect": MIN_VALIDATION_EFFECT, "minimumCoverage": MIN_VALIDATION_COVERAGE,
            "maximumSingleAssetShare": MAX_CASE_ASSET_SHARE,
            "rankStability": {"strata": ["top50", "rank51to200"], "minimumEvents": MIN_STRATUM_EVENTS, "minimumBlocks": MIN_STRATUM_BLOCKS},
            "validationRule": "Historical holdout and post-freeze prospective cohorts must both pass before validated status."
        }
        provisional = connection.execute(
            """SELECT * FROM transition_discovery_candidates
            WHERE contract_version=? AND status='provisional' AND promotable=1 ORDER BY candidate_id""",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchall()
        for row in provisional:
            snapshot = _canonical_snapshot(row)
            fingerprint = _fingerprint(snapshot)
            frozen = connection.execute(
                "SELECT * FROM transition_validation_candidates WHERE contract_version=? AND candidate_id=?",
                (ACTIVE_CONTRACT_VERSION, row["candidate_id"]),
            ).fetchone()
            if frozen is None:
                connection.execute(
                    """INSERT INTO transition_validation_candidates(
                    contract_version,validation_version,candidate_id,discovery_fingerprint,frozen_at,
                    discovery_snapshot_json,status,reason) VALUES(?,?,?,?,?,?,?,?)""",
                    (ACTIVE_CONTRACT_VERSION, VALIDATION_VERSION, row["candidate_id"], fingerprint, now,
                     json.dumps(snapshot, sort_keys=True, separators=(",", ":")), "frozen", "Exact Phase 6 candidate frozen for validation."),
                )
            # Phase 6 continues learning after a freeze for other candidates.
            # This candidate's immutable snapshot—not its later exploratory row—
            # is the validation contract.
        frozen_rows = connection.execute(
            "SELECT * FROM transition_validation_candidates WHERE contract_version=? ORDER BY candidate_id",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchall()
        adjusted_alpha = VALIDATION_ALPHA / max(1, len(frozen_rows))
        for frozen in frozen_rows:
            snapshot = json.loads(frozen["discovery_snapshot_json"])
            expected_sign = 1 if snapshot.get("effect_direction") == "higher_before_transition" else -1
            cohort_results: dict[str, dict[str, Any]] = {}
            for cohort in ("historical_holdout", "prospective"):
                scores, eligible = _candidate_scores(connection, snapshot, cohort, frozen["frozen_at"])
                connection.execute(
                    "DELETE FROM transition_validation_scores WHERE contract_version=? AND candidate_id=? AND cohort=?",
                    (ACTIVE_CONTRACT_VERSION, frozen["candidate_id"], cohort),
                )
                for item in scores:
                    connection.execute(
                        """INSERT INTO transition_validation_scores(
                        contract_version,validation_version,candidate_id,event_id,cohort,block_at,case_cg_id,
                        case_rank,risk_set_members,case_percentile,centered_score) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                        (ACTIVE_CONTRACT_VERSION, VALIDATION_VERSION, frozen["candidate_id"], item["eventId"], cohort,
                         item["blockAt"], item["caseCgId"], item["caseRank"], item["riskSetMembers"],
                         item["casePercentile"], item["score"]),
                    )
                result = _evaluate_cohort(scores, eligible, expected_sign, adjusted_alpha)
                cohort_results[cohort] = result
                connection.execute(
                    """INSERT OR REPLACE INTO transition_validation_results(
                    contract_version,validation_version,candidate_id,cohort,eligible_events,scored_events,
                    independent_blocks,score,ci_low,ci_high,p_value,adjusted_alpha,event_coverage,
                    largest_case_asset_share,top50_events,top50_score,rest_events,rest_score,direction_stable,
                    passed,status,reason,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (ACTIVE_CONTRACT_VERSION, VALIDATION_VERSION, frozen["candidate_id"], cohort,
                     result["eligibleEvents"], result["scoredEvents"], result["blocks"], result["score"],
                     result["ciLow"], result["ciHigh"], result["p"], result["adjustedAlpha"], result["coverage"],
                     result["largestCaseAssetShare"], result["top50Events"], result["top50Score"],
                     result["restEvents"], result["restScore"], int(result["directionStable"]), int(result["passed"]),
                     result["status"], result["reason"], now),
                )
            historical, prospective = cohort_results["historical_holdout"], cohort_results["prospective"]
            if historical["status"] == "rejected" or prospective["status"] == "rejected":
                status, reason = "rejected", "At least one validation cohort rejected the frozen candidate."
            elif historical["passed"] and prospective["passed"]:
                status, reason = "validated", "Historical holdout and post-freeze prospective cohorts both passed."
            else:
                status, reason = "collecting", "Waiting for both validation cohorts to complete their frozen requirements."
            connection.execute(
                "UPDATE transition_validation_candidates SET status=?,reason=? WHERE contract_version=? AND candidate_id=?",
                (status, reason, ACTIVE_CONTRACT_VERSION, frozen["candidate_id"]),
            )
        final_rows = connection.execute(
            "SELECT status,COUNT(*) count FROM transition_validation_candidates WHERE contract_version=? GROUP BY status",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchall()
        status_counts = {row["status"]: row["count"] for row in final_rows}
        status = "sealed_waiting_for_phase6" if not frozen_rows else "validation_live"
        connection.execute(
            """INSERT OR REPLACE INTO transition_validation_contracts(
            contract_version,validation_version,discovery_version,installed_at,last_refreshed_at,
            last_feature_run_id,policy_json,status) VALUES(?,?,?,?,?,?,?,?)""",
            (ACTIVE_CONTRACT_VERSION, VALIDATION_VERSION, DISCOVERY_VERSION,
             connection.execute("SELECT COALESCE((SELECT installed_at FROM transition_validation_contracts WHERE contract_version=?),?)", (ACTIVE_CONTRACT_VERSION, now)).fetchone()[0],
             now, latest_run, json.dumps(policy, separators=(",", ":")), status),
        )
        connection.commit()
        prospective_scores = connection.execute(
            "SELECT COUNT(*) FROM transition_validation_scores WHERE contract_version=? AND cohort='prospective'",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()[0]
        return {"status": status, "frozenCandidates": len(frozen_rows), "candidateStatuses": status_counts,
                "holdoutOpened": bool(frozen_rows), "prospectiveUsed": prospective_scores > 0,
                "latestFeatureRunId": latest_run}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def transition_validation_summary(path: str | Path) -> dict[str, Any]:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        _ensure_schema(connection)
        contract = connection.execute(
            "SELECT * FROM transition_validation_contracts WHERE contract_version=?", (ACTIVE_CONTRACT_VERSION,)
        ).fetchone()
        if contract is None:
            return {"status": "not_installed", "contractVersion": ACTIVE_CONTRACT_VERSION,
                    "validationVersion": VALIDATION_VERSION, "holdoutOpened": False, "prospectiveUsed": False}
        candidates = [dict(row) for row in connection.execute(
            "SELECT * FROM transition_validation_candidates WHERE contract_version=? ORDER BY candidate_id",
            (ACTIVE_CONTRACT_VERSION,),
        )]
        results = [dict(row) for row in connection.execute(
            "SELECT * FROM transition_validation_results WHERE contract_version=? ORDER BY candidate_id,cohort",
            (ACTIVE_CONTRACT_VERSION,),
        )]
        score_counts = {row["cohort"]: row["count"] for row in connection.execute(
            "SELECT cohort,COUNT(*) count FROM transition_validation_scores WHERE contract_version=? GROUP BY cohort",
            (ACTIVE_CONTRACT_VERSION,),
        )}
        statuses = Counter(row["status"] for row in candidates)
        prospective_before_freeze = connection.execute(
            """SELECT COUNT(*) FROM transition_validation_scores s
            JOIN transition_validation_candidates c ON c.contract_version=s.contract_version AND c.candidate_id=s.candidate_id
            JOIN token_transition_events e ON e.contract_version=s.contract_version AND e.id=s.event_id
            WHERE s.contract_version=? AND s.cohort='prospective' AND e.event_at<=c.frozen_at""",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()[0]
        fingerprints_valid = True
        definitions_available = True
        for candidate in candidates:
            try:
                snapshot = json.loads(candidate["discovery_snapshot_json"])
            except (TypeError, json.JSONDecodeError):
                fingerprints_valid = False
                continue
            if _fingerprint(snapshot) != candidate["discovery_fingerprint"]:
                fingerprints_valid = False
            current = connection.execute(
                "SELECT candidate_id,horizon,direction,lag_minutes,feature_name FROM transition_discovery_candidates WHERE contract_version=? AND candidate_id=?",
                (ACTIVE_CONTRACT_VERSION, candidate["candidate_id"]),
            ).fetchone()
            if current is None or any(current[field] != snapshot[field] for field in ("candidate_id","horizon","direction","lag_minutes","feature_name")):
                definitions_available = False
        return {
            "status": contract["status"], "contractVersion": contract["contract_version"],
            "validationVersion": contract["validation_version"], "discoveryVersion": contract["discovery_version"],
            "installedAt": contract["installed_at"], "lastRefreshedAt": contract["last_refreshed_at"],
            "lastFeatureRunId": contract["last_feature_run_id"], "policy": json.loads(contract["policy_json"]),
            "frozenCandidates": len(candidates), "candidateStatuses": dict(statuses),
            "validatedCandidates": statuses.get("validated", 0), "scoreCounts": score_counts,
            "holdoutOpened": bool(candidates), "prospectiveUsed": score_counts.get("prospective", 0) > 0,
            "results": results,
            "integrity": {"frozenFingerprintsValid": fingerprints_valid,
                          "frozenDefinitionsAvailable": definitions_available,
                          "prospectiveScoresBeforeFreeze": prospective_before_freeze,
                          "sealedWithoutCandidate": not candidates and not results and not score_counts},
            "gateReason": "No Phase 6 candidate is eligible for validation." if not candidates else "Frozen candidates are being evaluated without changing their definitions.",
            "researchBoundary": "Phase 7 validates frozen candidates only. It cannot create, tune or rescue a Phase 6 candidate.",
        }
    finally:
        connection.close()

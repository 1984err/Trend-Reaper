from __future__ import annotations

import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .market_internals import CALCULATION_VERSION
from .research_archive import ACTIVE_CONTRACT_VERSION


STATE_HISTORY_VERSION = "token-state-history-v1"
HORIZONS = {"24h": "change_24h", "7d": "change_7d"}
MAX_CONTINUITY_GAP_MINUTES = 22.5

SCHEMA = """
CREATE TABLE IF NOT EXISTS token_state_contracts(
 contract_version TEXT PRIMARY KEY,
 state_history_version TEXT NOT NULL,
 source_calculation_version TEXT NOT NULL,
 created_at TEXT NOT NULL,
 prospective_start_run_id INTEGER NOT NULL,
 prospective_start_at TEXT,
 status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS token_state_observations(
 contract_version TEXT NOT NULL,
 state_history_version TEXT NOT NULL,
 source_calculation_version TEXT NOT NULL,
 evidence_class TEXT NOT NULL CHECK(evidence_class IN ('historical_reconstruction','prospective')),
 run_id INTEGER NOT NULL,
 captured_at TEXT NOT NULL,
 cg_id TEXT NOT NULL,
 symbol TEXT NOT NULL,
 universe_rank INTEGER NOT NULL,
 horizon TEXT NOT NULL CHECK(horizon IN ('24h','7d')),
 source_change REAL,
 column_state TEXT NOT NULL CHECK(column_state IN ('winner','loser','unchanged','missing')),
 prior_observed_state TEXT,
 state_entry_run_id INTEGER NOT NULL,
 state_entry_at TEXT NOT NULL,
 observed_snapshot_count INTEGER NOT NULL,
 observed_exposure_minutes REAL NOT NULL,
 calendar_elapsed_minutes REAL NOT NULL,
 gap_from_prior_minutes REAL,
 continuity_status TEXT NOT NULL,
 censored_prior_state INTEGER NOT NULL DEFAULT 0,
 censor_reason TEXT,
 PRIMARY KEY(contract_version,run_id,cg_id,horizon)
);
CREATE INDEX IF NOT EXISTS idx_token_state_asset_time
 ON token_state_observations(contract_version,cg_id,horizon,run_id);
CREATE INDEX IF NOT EXISTS idx_token_state_risk_set
 ON token_state_observations(contract_version,evidence_class,horizon,column_state,run_id);
CREATE TABLE IF NOT EXISTS token_state_censors(
 id INTEGER PRIMARY KEY,
 contract_version TEXT NOT NULL,
 state_history_version TEXT NOT NULL,
 source_calculation_version TEXT NOT NULL,
 evidence_class TEXT NOT NULL CHECK(evidence_class IN ('historical_reconstruction','prospective')),
 detected_run_id INTEGER NOT NULL,
 detected_at TEXT NOT NULL,
 cg_id TEXT NOT NULL,
 symbol TEXT,
 horizon TEXT NOT NULL CHECK(horizon IN ('24h','7d')),
 prior_state TEXT NOT NULL,
 prior_state_entry_run_id INTEGER NOT NULL,
 prior_state_entry_at TEXT NOT NULL,
 prior_last_observed_run_id INTEGER NOT NULL,
 prior_last_observed_at TEXT NOT NULL,
 reason TEXT NOT NULL CHECK(reason IN ('universe_exit','missing_value','provider_gap','contract_boundary')),
 UNIQUE(contract_version,detected_run_id,cg_id,horizon,reason)
);
CREATE INDEX IF NOT EXISTS idx_token_state_censors_asset
 ON token_state_censors(contract_version,cg_id,horizon,detected_run_id);
"""


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _minutes(after: str, before: str) -> float:
    return max(0.0, (_parse_time(after) - _parse_time(before)).total_seconds() / 60)


def _column_state(value: Any) -> tuple[float | None, str]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None, "missing"
    if not math.isfinite(number):
        return None, "missing"
    return number, "winner" if number > 0 else "loser" if number < 0 else "unchanged"


def _ensure_schema(connection: sqlite3.Connection) -> None:
    present = connection.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name IN ('token_state_contracts','token_state_observations','token_state_censors')"
    ).fetchone()[0]
    if present == 3:
        return
    connection.executescript(SCHEMA)
    connection.execute("PRAGMA optimize")


def ensure_token_state_schema(connection: sqlite3.Connection) -> None:
    _ensure_schema(connection)


def _ensure_contract(
    connection: sqlite3.Connection,
    *,
    first_prospective_run_id: int,
    first_prospective_at: str | None,
) -> sqlite3.Row:
    connection.row_factory = sqlite3.Row
    _ensure_schema(connection)
    row = connection.execute(
        "SELECT * FROM token_state_contracts WHERE contract_version=?",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    if row is None:
        connection.execute(
            "INSERT INTO token_state_contracts(contract_version,state_history_version,source_calculation_version,created_at,prospective_start_run_id,prospective_start_at,status) VALUES(?,?,?,?,?,?,?)",
            (
                ACTIVE_CONTRACT_VERSION,
                STATE_HISTORY_VERSION,
                CALCULATION_VERSION,
                datetime.now(timezone.utc).isoformat(),
                first_prospective_run_id,
                first_prospective_at,
                "active",
            ),
        )
        row = connection.execute(
            "SELECT * FROM token_state_contracts WHERE contract_version=?",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()
    if (
        row["state_history_version"] != STATE_HISTORY_VERSION
        or row["source_calculation_version"] != CALCULATION_VERSION
        or row["status"] != "active"
    ):
        raise RuntimeError("Token state contract does not match the active history engine.")
    return row


def _insert_censor(
    connection: sqlite3.Connection,
    *,
    row: sqlite3.Row,
    detected_run_id: int,
    detected_at: str,
    reason: str,
    evidence_class: str,
) -> None:
    if row["column_state"] == "missing":
        return
    connection.execute(
        """INSERT OR IGNORE INTO token_state_censors(
        contract_version,state_history_version,source_calculation_version,evidence_class,
        detected_run_id,detected_at,cg_id,symbol,horizon,prior_state,
        prior_state_entry_run_id,prior_state_entry_at,prior_last_observed_run_id,
        prior_last_observed_at,reason) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            ACTIVE_CONTRACT_VERSION,
            STATE_HISTORY_VERSION,
            CALCULATION_VERSION,
            evidence_class,
            detected_run_id,
            detected_at,
            row["cg_id"],
            row["symbol"],
            row["horizon"],
            row["column_state"],
            row["state_entry_run_id"],
            row["state_entry_at"],
            row["run_id"],
            row["captured_at"],
            reason,
        ),
    )


def record_token_state_run(connection: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    """Atomically add the two horizon-state observations for one internals run."""
    connection.row_factory = sqlite3.Row
    run = connection.execute("SELECT * FROM internals_runs WHERE id=?", (run_id,)).fetchone()
    if run is None:
        raise KeyError(f"Internals run {run_id} does not exist.")
    if run["calculation_version"] != CALCULATION_VERSION:
        raise RuntimeError("Token state history accepts only the active internals calculation version.")
    contract = _ensure_contract(
        connection,
        first_prospective_run_id=run_id,
        first_prospective_at=run["captured_at"],
    )
    evidence_class = "prospective" if run_id >= contract["prospective_start_run_id"] else "historical_reconstruction"
    if evidence_class == "prospective" and contract["prospective_start_at"] is None:
        connection.execute(
            "UPDATE token_state_contracts SET prospective_start_at=? WHERE contract_version=?",
            (run["captured_at"], ACTIVE_CONTRACT_VERSION),
        )

    assets = connection.execute(
        "SELECT * FROM internals_assets WHERE run_id=? ORDER BY universe_rank",
        (run_id,),
    ).fetchall()
    expected = len(assets) * len(HORIZONS)
    existing = connection.execute(
        "SELECT COUNT(*) FROM token_state_observations WHERE contract_version=? AND run_id=?",
        (ACTIVE_CONTRACT_VERSION, run_id),
    ).fetchone()[0]
    if existing:
        if existing != expected:
            raise RuntimeError(f"Token state run {run_id} is partial: {existing} of {expected} observations.")
        return {"runId": run_id, "observations": existing, "evidenceClass": evidence_class, "status": "already_recorded"}

    previous_run = connection.execute(
        "SELECT id,captured_at FROM internals_runs WHERE calculation_version=? AND id<? ORDER BY id DESC LIMIT 1",
        (CALCULATION_VERSION, run_id),
    ).fetchone()
    previous_rows: dict[tuple[str, str], sqlite3.Row] = {}
    previous_members: set[str] = set()
    if previous_run is not None:
        previous_members = {
            row[0] for row in connection.execute("SELECT cg_id FROM internals_assets WHERE run_id=?", (previous_run["id"],))
        }
        previous_rows = {
            (row["cg_id"], row["horizon"]): row
            for row in connection.execute(
                "SELECT * FROM token_state_observations WHERE contract_version=? AND run_id=?",
                (ACTIVE_CONTRACT_VERSION, previous_run["id"]),
            )
        }
    gap_minutes = _minutes(run["captured_at"], previous_run["captured_at"]) if previous_run else None
    provider_gap = gap_minutes is not None and gap_minutes > MAX_CONTINUITY_GAP_MINUTES

    current_ids = {row["cg_id"] for row in assets}
    latest_known_rows = dict(previous_rows)
    for reentry_id in current_ids - previous_members:
        for horizon in HORIZONS:
            latest = connection.execute(
                "SELECT * FROM token_state_observations WHERE contract_version=? AND cg_id=? AND horizon=? AND run_id<? ORDER BY run_id DESC LIMIT 1",
                (ACTIVE_CONTRACT_VERSION,reentry_id,horizon,run_id),
            ).fetchone()
            if latest is not None:
                latest_known_rows[(reentry_id,horizon)] = latest
    if previous_run is not None:
        for missing_id in previous_members - current_ids:
            for horizon in HORIZONS:
                prior = previous_rows.get((missing_id, horizon))
                if prior is not None:
                    _insert_censor(
                        connection,
                        row=prior,
                        detected_run_id=run_id,
                        detected_at=run["captured_at"],
                        reason="universe_exit",
                        evidence_class=evidence_class,
                    )

    inserted = 0
    censor_count_before = connection.total_changes
    for asset in assets:
        for horizon, source_field in HORIZONS.items():
            source_change, state = _column_state(asset[source_field])
            prior = previous_rows.get((asset["cg_id"], horizon))
            last_known = latest_known_rows.get((asset["cg_id"], horizon))
            continuity_status = "started"
            censored_prior = 0
            censor_reason = None
            same_evidence = prior is not None and prior["evidence_class"] == evidence_class
            continuous = prior is not None and same_evidence and not provider_gap

            if prior is not None and not same_evidence:
                _insert_censor(connection,row=prior,detected_run_id=run_id,detected_at=run["captured_at"],reason="contract_boundary",evidence_class=evidence_class)
                continuity_status, censored_prior, censor_reason = "started_at_contract_boundary", 1, "contract_boundary"
            elif prior is not None and provider_gap:
                _insert_censor(connection,row=prior,detected_run_id=run_id,detected_at=run["captured_at"],reason="provider_gap",evidence_class=evidence_class)
                continuity_status, censored_prior, censor_reason = "restarted_after_provider_gap", 1, "provider_gap"
            elif prior is not None and state == "missing" and prior["column_state"] != "missing":
                _insert_censor(connection,row=prior,detected_run_id=run_id,detected_at=run["captured_at"],reason="missing_value",evidence_class=evidence_class)
                continuity_status, censored_prior, censor_reason = "missing_started", 1, "missing_value"
            elif prior is not None and prior["column_state"] == "missing" and state != "missing":
                continuity_status = "restarted_after_missing"
            elif continuous and prior["column_state"] == state:
                continuity_status = "missing_continued" if state == "missing" else "continued"
            elif continuous:
                continuity_status = "state_changed"
            elif asset["cg_id"] in previous_members:
                continuity_status = "restarted_without_prior_state"
            elif prior is None and previous_run is not None:
                continuity_status = "reentered_after_universe_exit" if last_known is not None else "entered_universe"

            if continuous and prior["column_state"] == state:
                state_entry_run_id = prior["state_entry_run_id"]
                state_entry_at = prior["state_entry_at"]
                observed_count = prior["observed_snapshot_count"] + 1
                observed_exposure = prior["observed_exposure_minutes"] + (gap_minutes or 0)
                calendar_elapsed = _minutes(run["captured_at"], state_entry_at)
            else:
                state_entry_run_id = run_id
                state_entry_at = run["captured_at"]
                observed_count = 1
                observed_exposure = 0.0
                calendar_elapsed = 0.0

            connection.execute(
                """INSERT INTO token_state_observations(
                contract_version,state_history_version,source_calculation_version,evidence_class,
                run_id,captured_at,cg_id,symbol,universe_rank,horizon,source_change,
                column_state,prior_observed_state,state_entry_run_id,state_entry_at,
                observed_snapshot_count,observed_exposure_minutes,calendar_elapsed_minutes,
                gap_from_prior_minutes,continuity_status,censored_prior_state,censor_reason)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    ACTIVE_CONTRACT_VERSION,STATE_HISTORY_VERSION,CALCULATION_VERSION,evidence_class,
                    run_id,run["captured_at"],asset["cg_id"],asset["symbol"],asset["universe_rank"],horizon,
                    source_change,state,last_known["column_state"] if last_known is not None else None,
                    state_entry_run_id,state_entry_at,observed_count,observed_exposure,calendar_elapsed,
                    gap_minutes,continuity_status,censored_prior,censor_reason,
                ),
            )
            inserted += 1

    censors_added = connection.total_changes - censor_count_before - inserted
    return {
        "runId": run_id,
        "observations": inserted,
        "censorsAdded": max(0, censors_added),
        "evidenceClass": evidence_class,
        "providerGap": provider_gap,
        "status": "recorded",
    }


def backfill_token_state_history(path: str | Path) -> dict[str, Any]:
    """Reconstruct existing active-version runs without calling them prospective."""
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        _ensure_schema(connection)
        latest = connection.execute(
            "SELECT id,captured_at FROM internals_runs WHERE calculation_version=? ORDER BY id DESC LIMIT 1",
            (CALCULATION_VERSION,),
        ).fetchone()
        if latest is None:
            connection.commit()
            return {"status": "waiting", "runs": 0, "observations": 0}
        contract = _ensure_contract(
            connection,
            first_prospective_run_id=latest["id"] + 1,
            first_prospective_at=None,
        )
        runs = connection.execute(
            "SELECT id FROM internals_runs WHERE calculation_version=? ORDER BY id",
            (CALCULATION_VERSION,),
        ).fetchall()
        recorded = 0
        observations = 0
        for row in runs:
            result = record_token_state_run(connection, int(row["id"]))
            if result["status"] == "recorded":
                recorded += 1
                observations += result["observations"]
        repaired_reentries = connection.execute(
            """UPDATE token_state_observations AS current
            SET prior_observed_state=(
              SELECT prior.column_state FROM token_state_observations AS prior
              WHERE prior.contract_version=current.contract_version
              AND prior.cg_id=current.cg_id AND prior.horizon=current.horizon
              AND prior.run_id<current.run_id ORDER BY prior.run_id DESC LIMIT 1
            ), continuity_status='reentered_after_universe_exit'
            WHERE current.contract_version=?
            AND current.continuity_status='entered_universe'
            AND EXISTS(
              SELECT 1 FROM token_state_observations AS prior
              WHERE prior.contract_version=current.contract_version
              AND prior.cg_id=current.cg_id AND prior.horizon=current.horizon
              AND prior.run_id<current.run_id
            )""",
            (ACTIVE_CONTRACT_VERSION,),
        ).rowcount
        connection.commit()
        return {
            "status": "complete",
            "contractVersion": ACTIVE_CONTRACT_VERSION,
            "stateHistoryVersion": STATE_HISTORY_VERSION,
            "prospectiveStartRunId": contract["prospective_start_run_id"],
            "sourceRuns": len(runs),
            "newlyRecordedRuns": recorded,
            "newObservations": observations,
            "reentryLineageRepaired": repaired_reentries,
        }
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def token_state_history_summary(path: str | Path) -> dict[str, Any]:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        _ensure_schema(connection)
        contract = connection.execute(
            "SELECT * FROM token_state_contracts WHERE contract_version=?",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()
        if contract is None:
            return {"status":"not_installed","contractVersion":ACTIVE_CONTRACT_VERSION,"stateHistoryVersion":STATE_HISTORY_VERSION}
        source_runs = connection.execute(
            "SELECT COUNT(*),MAX(id),COALESCE(SUM(universe_count),0)*2 FROM internals_runs WHERE calculation_version=?",
            (CALCULATION_VERSION,),
        ).fetchone()
        history_runs = connection.execute(
            "SELECT COUNT(DISTINCT run_id),MAX(run_id),COUNT(*) FROM token_state_observations WHERE contract_version=?",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()
        evidence = {
            row[0]: {"runs": row[1], "observations": row[2]}
            for row in connection.execute(
                "SELECT evidence_class,COUNT(DISTINCT run_id),COUNT(*) FROM token_state_observations WHERE contract_version=? GROUP BY evidence_class",
                (ACTIVE_CONTRACT_VERSION,),
            )
        }
        latest_run_id = history_runs[1]
        latest_counts: dict[str, dict[str, int]] = {}
        if latest_run_id is not None:
            for row in connection.execute(
                "SELECT horizon,column_state,COUNT(*) FROM token_state_observations WHERE contract_version=? AND run_id=? GROUP BY horizon,column_state",
                (ACTIVE_CONTRACT_VERSION, latest_run_id),
            ):
                latest_counts.setdefault(row[0], {})[row[1]] = row[2]
        censors = {
            row[0]: row[1]
            for row in connection.execute(
                "SELECT reason,COUNT(*) FROM token_state_censors WHERE contract_version=? GROUP BY reason",
                (ACTIVE_CONTRACT_VERSION,),
            )
        }
        source_latest = source_runs[1]
        complete = (
            source_latest is not None
            and history_runs[1] == source_latest
            and history_runs[0] == source_runs[0]
            and history_runs[2] == source_runs[2]
        )
        return {
            "status": "live" if complete else "incomplete",
            "contractVersion": contract["contract_version"],
            "stateHistoryVersion": contract["state_history_version"],
            "sourceCalculationVersion": contract["source_calculation_version"],
            "prospectiveStartRunId": contract["prospective_start_run_id"],
            "prospectiveStartAt": contract["prospective_start_at"],
            "sourceRuns": source_runs[0],
            "recordedRuns": history_runs[0],
            "observations": history_runs[2],
            "expectedObservations": source_runs[2],
            "evidenceClasses": evidence,
            "latestRunId": latest_run_id,
            "latestCounts": latest_counts,
            "censorsByReason": censors,
            "integrity": {
                "sourceRunsCovered": complete,
                "latestSourceRunId": source_latest,
                "latestStateRunId": latest_run_id,
                "observationCountMatches": history_runs[2] == source_runs[2],
                "expectedRowsPerCompleteRun": "two per point-in-time universe member",
            },
        }
    finally:
        connection.close()

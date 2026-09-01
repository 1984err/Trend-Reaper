from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .market_internals import CALCULATION_VERSION
from .research_archive import ACTIVE_CONTRACT_VERSION
from .token_state_history import STATE_HISTORY_VERSION


TRANSITION_REGISTRY_VERSION = "token-transition-events-v1"
DIRECTION_BY_STATE = {
    "loser": ("loser_to_winner", "winner"),
    "winner": ("winner_to_loser", "loser"),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS token_transition_registry_contracts(
 contract_version TEXT PRIMARY KEY,
 registry_version TEXT NOT NULL,
 state_history_version TEXT NOT NULL,
 source_calculation_version TEXT NOT NULL,
 created_at TEXT NOT NULL,
 prospective_start_run_id INTEGER NOT NULL,
 status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS token_transition_registry_runs(
 contract_version TEXT NOT NULL,
 registry_version TEXT NOT NULL,
 source_calculation_version TEXT NOT NULL,
 evidence_class TEXT NOT NULL CHECK(evidence_class IN ('historical_reconstruction','prospective')),
 run_id INTEGER NOT NULL,
 captured_at TEXT NOT NULL,
 state_observations INTEGER NOT NULL,
 episodes_opened INTEGER NOT NULL,
 episodes_completed INTEGER NOT NULL,
 episodes_censored INTEGER NOT NULL,
 events_registered INTEGER NOT NULL,
 PRIMARY KEY(contract_version,run_id)
);
CREATE TABLE IF NOT EXISTS token_transition_episodes(
 id INTEGER PRIMARY KEY,
 contract_version TEXT NOT NULL,
 registry_version TEXT NOT NULL,
 state_history_version TEXT NOT NULL,
 source_calculation_version TEXT NOT NULL,
 evidence_class TEXT NOT NULL CHECK(evidence_class IN ('historical_reconstruction','prospective')),
 cg_id TEXT NOT NULL,
 symbol TEXT NOT NULL,
 horizon TEXT NOT NULL CHECK(horizon IN ('24h','7d')),
 direction TEXT NOT NULL CHECK(direction IN ('loser_to_winner','winner_to_loser')),
 start_state TEXT NOT NULL CHECK(start_state IN ('loser','winner')),
 target_state TEXT NOT NULL CHECK(target_state IN ('loser','winner')),
 start_run_id INTEGER NOT NULL,
 start_at TEXT NOT NULL,
 start_change REAL NOT NULL,
 start_rank INTEGER NOT NULL,
 last_observed_run_id INTEGER NOT NULL,
 last_observed_at TEXT NOT NULL,
 last_observed_state TEXT NOT NULL CHECK(last_observed_state IN ('loser','winner','unchanged')),
 last_observed_change REAL NOT NULL,
 last_observed_rank INTEGER NOT NULL,
 observed_snapshot_count INTEGER NOT NULL,
 observed_exposure_minutes REAL NOT NULL,
 calendar_elapsed_minutes REAL NOT NULL,
 unchanged_observation_count INTEGER NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('open','completed','censored')),
 end_run_id INTEGER,
 end_at TEXT,
 end_state TEXT,
 end_change REAL,
 end_rank INTEGER,
 censor_reason TEXT,
 UNIQUE(contract_version,cg_id,horizon,start_run_id,direction)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_transition_episode_one_open
 ON token_transition_episodes(contract_version,cg_id,horizon)
 WHERE status='open';
CREATE INDEX IF NOT EXISTS idx_transition_episode_risk_set
 ON token_transition_episodes(contract_version,evidence_class,horizon,direction,status,start_run_id);
CREATE TABLE IF NOT EXISTS token_transition_events(
 id INTEGER PRIMARY KEY,
 episode_id INTEGER NOT NULL UNIQUE,
 contract_version TEXT NOT NULL,
 registry_version TEXT NOT NULL,
 state_history_version TEXT NOT NULL,
 source_calculation_version TEXT NOT NULL,
 evidence_class TEXT NOT NULL CHECK(evidence_class IN ('historical_reconstruction','prospective')),
 cg_id TEXT NOT NULL,
 symbol TEXT NOT NULL,
 horizon TEXT NOT NULL CHECK(horizon IN ('24h','7d')),
 direction TEXT NOT NULL CHECK(direction IN ('loser_to_winner','winner_to_loser')),
 from_state TEXT NOT NULL CHECK(from_state IN ('loser','winner')),
 to_state TEXT NOT NULL CHECK(to_state IN ('loser','winner')),
 start_run_id INTEGER NOT NULL,
 start_at TEXT NOT NULL,
 event_run_id INTEGER NOT NULL,
 event_at TEXT NOT NULL,
 start_change REAL NOT NULL,
 prior_observed_run_id INTEGER NOT NULL,
 prior_observed_at TEXT NOT NULL,
 prior_observed_state TEXT NOT NULL CHECK(prior_observed_state IN ('loser','winner','unchanged')),
 prior_change REAL NOT NULL,
 event_change REAL NOT NULL,
 start_rank INTEGER NOT NULL,
 event_rank INTEGER NOT NULL,
 observed_snapshot_count INTEGER NOT NULL,
 observed_exposure_minutes REAL NOT NULL,
 calendar_elapsed_minutes REAL NOT NULL,
 unchanged_observation_count INTEGER NOT NULL,
 boundary_path TEXT NOT NULL CHECK(boundary_path IN ('direct_sign_flip','via_unchanged')),
 UNIQUE(contract_version,event_run_id,cg_id,horizon,direction)
);
CREATE INDEX IF NOT EXISTS idx_transition_event_research
 ON token_transition_events(contract_version,evidence_class,horizon,direction,event_run_id);
"""


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _minutes(after: str, before: str) -> float:
    return max(0.0, (_parse_time(after) - _parse_time(before)).total_seconds() / 60)


def _ensure_schema(connection: sqlite3.Connection) -> None:
    present = connection.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name IN "
        "('token_transition_registry_contracts','token_transition_registry_runs','token_transition_episodes','token_transition_events')"
    ).fetchone()[0]
    if present == 4:
        return
    connection.executescript(SCHEMA)
    connection.execute("PRAGMA optimize")


def ensure_transition_registry_schema(connection: sqlite3.Connection) -> None:
    _ensure_schema(connection)


def _ensure_contract(connection: sqlite3.Connection) -> sqlite3.Row:
    connection.row_factory = sqlite3.Row
    _ensure_schema(connection)
    state_contract = connection.execute(
        "SELECT * FROM token_state_contracts WHERE contract_version=?",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    if state_contract is None:
        raise RuntimeError("Phase 4 requires the active Phase 3 token-state contract.")
    row = connection.execute(
        "SELECT * FROM token_transition_registry_contracts WHERE contract_version=?",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    if row is None:
        connection.execute(
            "INSERT INTO token_transition_registry_contracts(contract_version,registry_version,state_history_version,source_calculation_version,created_at,prospective_start_run_id,status) VALUES(?,?,?,?,?,?,?)",
            (
                ACTIVE_CONTRACT_VERSION,
                TRANSITION_REGISTRY_VERSION,
                STATE_HISTORY_VERSION,
                CALCULATION_VERSION,
                datetime.now(timezone.utc).isoformat(),
                state_contract["prospective_start_run_id"],
                "active",
            ),
        )
        row = connection.execute(
            "SELECT * FROM token_transition_registry_contracts WHERE contract_version=?",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()
    expected = (
        TRANSITION_REGISTRY_VERSION,
        STATE_HISTORY_VERSION,
        CALCULATION_VERSION,
        state_contract["prospective_start_run_id"],
        "active",
    )
    actual = (
        row["registry_version"],
        row["state_history_version"],
        row["source_calculation_version"],
        row["prospective_start_run_id"],
        row["status"],
    )
    if actual != expected:
        raise RuntimeError("Transition registry does not match the active state-history contract.")
    return row


def _open_episode(connection: sqlite3.Connection, cg_id: str, horizon: str) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM token_transition_episodes WHERE contract_version=? AND cg_id=? AND horizon=? AND status='open'",
        (ACTIVE_CONTRACT_VERSION, cg_id, horizon),
    ).fetchone()


def _open_directional_episode(connection: sqlite3.Connection, observation: sqlite3.Row) -> int:
    state = observation["column_state"]
    direction, target = DIRECTION_BY_STATE[state]
    cursor = connection.execute(
        """INSERT INTO token_transition_episodes(
        contract_version,registry_version,state_history_version,source_calculation_version,evidence_class,
        cg_id,symbol,horizon,direction,start_state,target_state,start_run_id,start_at,start_change,start_rank,
        last_observed_run_id,last_observed_at,last_observed_state,last_observed_change,last_observed_rank,
        observed_snapshot_count,observed_exposure_minutes,calendar_elapsed_minutes,unchanged_observation_count,status)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            ACTIVE_CONTRACT_VERSION,TRANSITION_REGISTRY_VERSION,STATE_HISTORY_VERSION,CALCULATION_VERSION,
            observation["evidence_class"],observation["cg_id"],observation["symbol"],observation["horizon"],
            direction,state,target,observation["run_id"],observation["captured_at"],observation["source_change"],
            observation["universe_rank"],observation["run_id"],observation["captured_at"],state,
            observation["source_change"],observation["universe_rank"],1,0.0,0.0,0,"open",
        ),
    )
    return int(cursor.lastrowid)


def _censor_open_episode(
    connection: sqlite3.Connection,
    *,
    cg_id: str,
    horizon: str,
    detected_run_id: int,
    detected_at: str,
    reason: str,
    current_evidence_class: str,
) -> bool:
    episode = _open_episode(connection, cg_id, horizon)
    if episode is None:
        return False
    effective_reason = "contract_boundary" if episode["evidence_class"] != current_evidence_class else reason
    connection.execute(
        """UPDATE token_transition_episodes SET status='censored',end_run_id=?,end_at=?,end_state=NULL,
        end_change=NULL,end_rank=NULL,censor_reason=?,calendar_elapsed_minutes=? WHERE id=?""",
        (
            detected_run_id,detected_at,effective_reason,
            _minutes(detected_at, episode["start_at"]),episode["id"],
        ),
    )
    return True


def _advance_episode(connection: sqlite3.Connection, episode: sqlite3.Row, observation: sqlite3.Row) -> None:
    elapsed = _minutes(observation["captured_at"], episode["last_observed_at"])
    connection.execute(
        """UPDATE token_transition_episodes SET last_observed_run_id=?,last_observed_at=?,last_observed_state=?,
        last_observed_change=?,last_observed_rank=?,observed_snapshot_count=observed_snapshot_count+1,
        observed_exposure_minutes=observed_exposure_minutes+?,calendar_elapsed_minutes=?,
        unchanged_observation_count=unchanged_observation_count+? WHERE id=?""",
        (
            observation["run_id"],observation["captured_at"],observation["column_state"],
            observation["source_change"],observation["universe_rank"],elapsed,
            _minutes(observation["captured_at"], episode["start_at"]),
            1 if observation["column_state"] == "unchanged" else 0,episode["id"],
        ),
    )


def _complete_episode(connection: sqlite3.Connection, episode: sqlite3.Row, observation: sqlite3.Row) -> int:
    exposure = float(episode["observed_exposure_minutes"]) + _minutes(
        observation["captured_at"], episode["last_observed_at"]
    )
    calendar = _minutes(observation["captured_at"], episode["start_at"])
    observed_count = int(episode["observed_snapshot_count"]) + 1
    connection.execute(
        """UPDATE token_transition_episodes SET status='completed',last_observed_run_id=?,last_observed_at=?,
        last_observed_state=?,last_observed_change=?,last_observed_rank=?,observed_snapshot_count=?,
        observed_exposure_minutes=?,calendar_elapsed_minutes=?,end_run_id=?,end_at=?,end_state=?,end_change=?,
        end_rank=?,censor_reason=NULL WHERE id=?""",
        (
            observation["run_id"],observation["captured_at"],observation["column_state"],
            observation["source_change"],observation["universe_rank"],observed_count,exposure,calendar,
            observation["run_id"],observation["captured_at"],observation["column_state"],
            observation["source_change"],observation["universe_rank"],episode["id"],
        ),
    )
    cursor = connection.execute(
        """INSERT INTO token_transition_events(
        episode_id,contract_version,registry_version,state_history_version,source_calculation_version,
        evidence_class,cg_id,symbol,horizon,direction,from_state,to_state,start_run_id,start_at,event_run_id,
        event_at,start_change,prior_observed_run_id,prior_observed_at,prior_observed_state,prior_change,event_change,
        start_rank,event_rank,observed_snapshot_count,observed_exposure_minutes,calendar_elapsed_minutes,
        unchanged_observation_count,boundary_path)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            episode["id"],ACTIVE_CONTRACT_VERSION,TRANSITION_REGISTRY_VERSION,STATE_HISTORY_VERSION,
            CALCULATION_VERSION,episode["evidence_class"],episode["cg_id"],observation["symbol"],
            episode["horizon"],episode["direction"],episode["start_state"],episode["target_state"],
            episode["start_run_id"],episode["start_at"],observation["run_id"],observation["captured_at"],
            episode["start_change"],episode["last_observed_run_id"],episode["last_observed_at"],
            episode["last_observed_state"],episode["last_observed_change"],observation["source_change"],
            episode["start_rank"],observation["universe_rank"],observed_count,exposure,calendar,
            episode["unchanged_observation_count"],
            "via_unchanged" if episode["unchanged_observation_count"] else "direct_sign_flip",
        ),
    )
    return int(cursor.lastrowid)


def record_transition_run(connection: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    """Register literal transition episodes/events for one completed Phase 3 run."""
    connection.row_factory = sqlite3.Row
    _ensure_contract(connection)
    existing = connection.execute(
        "SELECT * FROM token_transition_registry_runs WHERE contract_version=? AND run_id=?",
        (ACTIVE_CONTRACT_VERSION, run_id),
    ).fetchone()
    if existing is not None:
        return {
            "runId": run_id,
            "events": existing["events_registered"],
            "evidenceClass": existing["evidence_class"],
            "status": "already_recorded",
        }

    later = connection.execute(
        "SELECT MIN(run_id) FROM token_transition_registry_runs WHERE contract_version=? AND run_id>?",
        (ACTIVE_CONTRACT_VERSION, run_id),
    ).fetchone()[0]
    if later is not None:
        raise RuntimeError(f"Transition run {run_id} cannot be inserted after later run {later}.")
    # A machine can update while its scheduled collector is already active.
    # Catch up any immutable Phase 3 runs inside the same transaction so the
    # first Phase 4 collection does not depend on a manual migration command.
    missing_prior_runs = connection.execute(
        """SELECT DISTINCT o.run_id FROM token_state_observations o
        LEFT JOIN token_transition_registry_runs r
          ON r.contract_version=o.contract_version AND r.run_id=o.run_id
        WHERE o.contract_version=? AND o.run_id<? AND r.run_id IS NULL ORDER BY o.run_id""",
        (ACTIVE_CONTRACT_VERSION, run_id),
    ).fetchall()
    for prior in missing_prior_runs:
        record_transition_run(connection, int(prior["run_id"]))
    previous_state_run = connection.execute(
        "SELECT MAX(run_id) FROM token_state_observations WHERE contract_version=? AND run_id<?",
        (ACTIVE_CONTRACT_VERSION, run_id),
    ).fetchone()[0]
    if previous_state_run is not None:
        previous_registered = connection.execute(
            "SELECT 1 FROM token_transition_registry_runs WHERE contract_version=? AND run_id=?",
            (ACTIVE_CONTRACT_VERSION, previous_state_run),
        ).fetchone()
        if previous_registered is None:
            raise RuntimeError(f"Transition run {run_id} requires earlier state run {previous_state_run} first.")

    observations = connection.execute(
        "SELECT * FROM token_state_observations WHERE contract_version=? AND run_id=? ORDER BY universe_rank,horizon",
        (ACTIVE_CONTRACT_VERSION, run_id),
    ).fetchall()
    if not observations:
        raise RuntimeError(f"Transition run {run_id} has no Phase 3 observations.")
    evidence_classes = {row["evidence_class"] for row in observations}
    if len(evidence_classes) != 1:
        raise RuntimeError(f"Transition run {run_id} mixes evidence classes.")
    evidence_class = next(iter(evidence_classes))
    captured_at = observations[0]["captured_at"]
    if any(row["captured_at"] != captured_at for row in observations):
        raise RuntimeError(f"Transition run {run_id} mixes observation timestamps.")

    opened = completed = censored = events = 0
    censor_rows = connection.execute(
        "SELECT * FROM token_state_censors WHERE contract_version=? AND detected_run_id=? ORDER BY cg_id,horizon,id",
        (ACTIVE_CONTRACT_VERSION, run_id),
    ).fetchall()
    for censor in censor_rows:
        censored += _censor_open_episode(
            connection,cg_id=censor["cg_id"],horizon=censor["horizon"],
            detected_run_id=run_id,detected_at=censor["detected_at"],reason=censor["reason"],
            current_evidence_class=evidence_class,
        )

    for observation in observations:
        state = observation["column_state"]
        episode = _open_episode(connection, observation["cg_id"], observation["horizon"])
        if state == "missing":
            if episode is not None:
                raise RuntimeError("A missing observation retained an uncensored transition episode.")
            continue
        if state == "unchanged":
            if episode is not None:
                if episode["evidence_class"] != evidence_class:
                    raise RuntimeError("Transition episode crossed an evidence boundary.")
                _advance_episode(connection, episode, observation)
            continue
        if episode is None:
            _open_directional_episode(connection, observation)
            opened += 1
            continue
        if episode["evidence_class"] != evidence_class:
            raise RuntimeError("Transition episode crossed an evidence boundary.")
        if state == episode["start_state"]:
            _advance_episode(connection, episode, observation)
            continue
        if state != episode["target_state"]:
            raise RuntimeError(f"Unexpected transition state {state} for episode {episode['id']}.")
        _complete_episode(connection, episode, observation)
        completed += 1
        events += 1
        _open_directional_episode(connection, observation)
        opened += 1

    connection.execute(
        """INSERT INTO token_transition_registry_runs(
        contract_version,registry_version,source_calculation_version,evidence_class,run_id,captured_at,
        state_observations,episodes_opened,episodes_completed,episodes_censored,events_registered)
        VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (
            ACTIVE_CONTRACT_VERSION,TRANSITION_REGISTRY_VERSION,CALCULATION_VERSION,evidence_class,run_id,
            captured_at,len(observations),opened,completed,censored,events,
        ),
    )
    return {
        "runId":run_id,"stateObservations":len(observations),"episodesOpened":opened,
        "episodesCompleted":completed,"episodesCensored":censored,"events":events,
        "evidenceClass":evidence_class,"status":"recorded",
    }


def backfill_transition_registry(path: str | Path) -> dict[str, Any]:
    """Reconstruct literal events from the immutable state ledger, without relabeling evidence."""
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        _ensure_contract(connection)
        runs = connection.execute(
            "SELECT DISTINCT run_id FROM token_state_observations WHERE contract_version=? ORDER BY run_id",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchall()
        newly_recorded = events = 0
        for row in runs:
            result = record_transition_run(connection, int(row["run_id"]))
            if result["status"] == "recorded":
                newly_recorded += 1
                events += result["events"]
        connection.commit()
        return {
            "status":"complete","contractVersion":ACTIVE_CONTRACT_VERSION,
            "registryVersion":TRANSITION_REGISTRY_VERSION,"stateRuns":len(runs),
            "newlyRecordedRuns":newly_recorded,"newEvents":events,
        }
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def transition_registry_summary(path: str | Path, *, recent_limit: int = 12) -> dict[str, Any]:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        _ensure_schema(connection)
        contract = connection.execute(
            "SELECT * FROM token_transition_registry_contracts WHERE contract_version=?",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()
        if contract is None:
            return {"status":"not_installed","contractVersion":ACTIVE_CONTRACT_VERSION,"registryVersion":TRANSITION_REGISTRY_VERSION}
        state_runs = connection.execute(
            "SELECT COUNT(DISTINCT run_id),MAX(run_id) FROM token_state_observations WHERE contract_version=?",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()
        registry_runs = connection.execute(
            "SELECT COUNT(*),MAX(run_id),COALESCE(SUM(state_observations),0) FROM token_transition_registry_runs WHERE contract_version=?",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()
        state_observations = connection.execute(
            "SELECT COUNT(*) FROM token_state_observations WHERE contract_version=?",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()[0]
        event_counts: dict[str, dict[str, dict[str, int]]] = {}
        for row in connection.execute(
            "SELECT evidence_class,horizon,direction,COUNT(*) FROM token_transition_events WHERE contract_version=? GROUP BY evidence_class,horizon,direction",
            (ACTIVE_CONTRACT_VERSION,),
        ):
            event_counts.setdefault(row[0], {}).setdefault(row[1], {})[row[2]] = row[3]
        episode_counts: dict[str, dict[str, dict[str, int]]] = {}
        for row in connection.execute(
            "SELECT status,horizon,direction,COUNT(*) FROM token_transition_episodes WHERE contract_version=? GROUP BY status,horizon,direction",
            (ACTIVE_CONTRACT_VERSION,),
        ):
            episode_counts.setdefault(row[0], {}).setdefault(row[1], {})[row[2]] = row[3]
        unresolved_counts: dict[str, dict[str, dict[str, int]]] = {}
        for row in connection.execute(
            "SELECT evidence_class,horizon,direction,COUNT(*) FROM token_transition_episodes WHERE contract_version=? AND status='open' GROUP BY evidence_class,horizon,direction",
            (ACTIVE_CONTRACT_VERSION,),
        ):
            unresolved_counts.setdefault(row[0], {}).setdefault(row[1], {})[row[2]] = row[3]
        censor_counts = {
            row[0]: row[1]
            for row in connection.execute(
                "SELECT COALESCE(censor_reason,'unknown'),COUNT(*) FROM token_transition_episodes WHERE contract_version=? AND status='censored' GROUP BY censor_reason",
                (ACTIVE_CONTRACT_VERSION,),
            )
        }
        recent_events = [dict(row) for row in connection.execute(
            """SELECT id,evidence_class,cg_id,symbol,horizon,direction,start_at,event_at,start_change,
            prior_change,event_change,observed_exposure_minutes,calendar_elapsed_minutes,boundary_path
            FROM token_transition_events WHERE contract_version=? ORDER BY event_run_id DESC,id DESC LIMIT ?""",
            (ACTIVE_CONTRACT_VERSION, recent_limit),
        )]
        event_total = connection.execute(
            "SELECT COUNT(*) FROM token_transition_events WHERE contract_version=?",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()[0]
        episode_total = connection.execute(
            "SELECT COUNT(*) FROM token_transition_episodes WHERE contract_version=?",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()[0]
        invalid_events = connection.execute(
            """SELECT COUNT(*) FROM token_transition_events WHERE contract_version=? AND NOT(
            (direction='loser_to_winner' AND from_state='loser' AND to_state='winner' AND start_change<0 AND event_change>0)
            OR (direction='winner_to_loser' AND from_state='winner' AND to_state='loser' AND start_change>0 AND event_change<0))""",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()[0]
        broken_links = connection.execute(
            """SELECT COUNT(*) FROM token_transition_episodes e LEFT JOIN token_transition_events v ON v.episode_id=e.id
            WHERE e.contract_version=? AND ((e.status='completed' AND v.id IS NULL) OR (e.status!='completed' AND v.id IS NOT NULL))""",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()[0]
        evidence_mismatches = connection.execute(
            """SELECT COUNT(*) FROM token_transition_events v JOIN token_transition_episodes e ON e.id=v.episode_id
            WHERE v.contract_version=? AND v.evidence_class!=e.evidence_class""",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()[0]
        complete = (
            state_runs[0] == registry_runs[0]
            and state_runs[1] == registry_runs[1]
            and state_observations == registry_runs[2]
            and invalid_events == 0
            and broken_links == 0
            and evidence_mismatches == 0
        )
        return {
            "status":"live" if complete else "incomplete","contractVersion":contract["contract_version"],
            "registryVersion":contract["registry_version"],"stateHistoryVersion":contract["state_history_version"],
            "sourceCalculationVersion":contract["source_calculation_version"],
            "prospectiveStartRunId":contract["prospective_start_run_id"],"stateRuns":state_runs[0],
            "processedRuns":registry_runs[0],"processedStateObservations":registry_runs[2],
            "events":event_total,"episodes":episode_total,"eventCounts":event_counts,
            "episodeCounts":episode_counts,"unresolvedCounts":unresolved_counts,
            "censorsByReason":censor_counts,"recentEvents":recent_events,
            "integrity":{
                "stateRunsCovered":complete,"latestStateRunId":state_runs[1],"latestRegistryRunId":registry_runs[1],
                "stateObservationCountMatches":state_observations==registry_runs[2],"invalidLiteralEvents":invalid_events,
                "brokenEpisodeEventLinks":broken_links,"crossEvidenceLinks":evidence_mismatches,
                "independenceWarning":"Raw token events and adjacent snapshots are correlated observations, not independent evidence units.",
            },
        }
    finally:
        connection.close()

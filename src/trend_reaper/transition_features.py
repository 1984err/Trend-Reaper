from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .market_internals import CALCULATION_VERSION
from .research_archive import ACTIVE_CONTRACT_VERSION
from .token_state_history import MAX_CONTINUITY_GAP_MINUTES, STATE_HISTORY_VERSION
from .token_transition_registry import TRANSITION_REGISTRY_VERSION


FEATURE_CONTRACT_VERSION = "transition-features-v1"
PATH_LAGS_MINUTES = (15, 60, 360, 1440, 4320)
MECHANICAL_BENCHMARK_LAG_MINUTES = 15
HORIZON_MINUTES = {"24h": 1440, "7d": 10080}

SCHEMA = """
CREATE TABLE IF NOT EXISTS transition_feature_contracts(
 contract_version TEXT PRIMARY KEY,
 feature_contract_version TEXT NOT NULL,
 registry_version TEXT NOT NULL,
 state_history_version TEXT NOT NULL,
 source_calculation_version TEXT NOT NULL,
 created_at TEXT NOT NULL,
 path_lags_json TEXT NOT NULL,
 mechanical_benchmark_lag_minutes INTEGER NOT NULL,
 prospective_start_run_id INTEGER NOT NULL,
 status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS transition_feature_runs(
 contract_version TEXT NOT NULL,
 feature_contract_version TEXT NOT NULL,
 evidence_class TEXT NOT NULL CHECK(evidence_class IN ('historical_reconstruction','prospective')),
 run_id INTEGER NOT NULL,
 captured_at TEXT NOT NULL,
 state_observations INTEGER NOT NULL,
 feature_observations INTEGER NOT NULL,
 events_processed INTEGER NOT NULL,
 path_rows INTEGER NOT NULL,
 risk_set_rows INTEGER NOT NULL,
 PRIMARY KEY(contract_version,run_id)
);
CREATE TABLE IF NOT EXISTS transition_feature_observations(
 contract_version TEXT NOT NULL,
 feature_contract_version TEXT NOT NULL,
 evidence_class TEXT NOT NULL CHECK(evidence_class IN ('historical_reconstruction','prospective')),
 run_id INTEGER NOT NULL,
 captured_at TEXT NOT NULL,
 cg_id TEXT NOT NULL,
 symbol TEXT NOT NULL,
 horizon TEXT NOT NULL CHECK(horizon IN ('24h','7d')),
 column_state TEXT NOT NULL CHECK(column_state IN ('winner','loser','unchanged','missing')),
 source_change REAL,
 distance_to_zero REAL,
 open_episode_id INTEGER,
 episode_direction TEXT CHECK(episode_direction IN ('loser_to_winner','winner_to_loser')),
 episode_start_run_id INTEGER,
 episode_start_at TEXT,
 episode_observed_snapshot_count INTEGER,
 episode_observed_exposure_minutes REAL,
 episode_calendar_elapsed_minutes REAL,
 universe_rank INTEGER NOT NULL,
 price REAL,
 change_1h REAL,
 change_24h REAL,
 change_7d REAL,
 market_cap REAL,
 cg_volume REAL,
 binance_quote_volume REAL,
 binance_trades REAL,
 hl_volume REAL,
 hl_open_interest REAL,
 hl_funding REAL,
 hl_premium REAL,
 rolling_return_delta_pp REAL,
 entering_log_move_pct REAL,
 expiring_log_move_pct REAL,
 reconstructed_log_delta_pct REAL,
 reported_log_delta_pct REAL,
 decomposition_residual_pct REAL,
 decomposition_status TEXT NOT NULL,
 market_features_json TEXT NOT NULL,
 PRIMARY KEY(contract_version,run_id,cg_id,horizon)
);
CREATE INDEX IF NOT EXISTS idx_transition_feature_episode_time
 ON transition_feature_observations(contract_version,open_episode_id,run_id);
CREATE INDEX IF NOT EXISTS idx_transition_feature_risk_anchor
 ON transition_feature_observations(contract_version,evidence_class,run_id,horizon,episode_direction,open_episode_id);
CREATE INDEX IF NOT EXISTS idx_transition_feature_decomposition
 ON transition_feature_observations(contract_version,horizon,decomposition_status);
CREATE TABLE IF NOT EXISTS transition_event_feature_paths(
 contract_version TEXT NOT NULL,
 feature_contract_version TEXT NOT NULL,
 event_id INTEGER NOT NULL,
 evidence_class TEXT NOT NULL CHECK(evidence_class IN ('historical_reconstruction','prospective')),
 horizon TEXT NOT NULL CHECK(horizon IN ('24h','7d')),
 direction TEXT NOT NULL CHECK(direction IN ('loser_to_winner','winner_to_loser')),
 lag_minutes INTEGER NOT NULL,
 target_at TEXT NOT NULL,
 feature_run_id INTEGER,
 feature_at TEXT,
 target_age_minutes REAL,
 path_status TEXT NOT NULL CHECK(path_status IN ('available','before_episode_start','no_observation_within_tolerance')),
 mechanical_boundary_benchmark INTEGER NOT NULL,
 candidate_eligible INTEGER NOT NULL,
 PRIMARY KEY(contract_version,event_id,lag_minutes)
);
CREATE INDEX IF NOT EXISTS idx_transition_path_research
 ON transition_event_feature_paths(contract_version,evidence_class,horizon,direction,lag_minutes,path_status,event_id);
CREATE TABLE IF NOT EXISTS transition_event_risk_sets(
 contract_version TEXT NOT NULL,
 feature_contract_version TEXT NOT NULL,
 event_id INTEGER NOT NULL,
 evidence_class TEXT NOT NULL CHECK(evidence_class IN ('historical_reconstruction','prospective')),
 anchor_run_id INTEGER NOT NULL,
 anchor_at TEXT NOT NULL,
 horizon TEXT NOT NULL CHECK(horizon IN ('24h','7d')),
 direction TEXT NOT NULL CHECK(direction IN ('loser_to_winner','winner_to_loser')),
 control_episode_id INTEGER NOT NULL,
 control_cg_id TEXT NOT NULL,
 control_symbol TEXT NOT NULL,
 feature_run_id INTEGER NOT NULL,
 is_case INTEGER NOT NULL,
 source_change REAL NOT NULL,
 distance_to_zero REAL NOT NULL,
 column_state TEXT NOT NULL CHECK(column_state IN ('winner','loser','unchanged')),
 episode_observed_snapshot_count INTEGER NOT NULL,
 episode_observed_exposure_minutes REAL NOT NULL,
 episode_calendar_elapsed_minutes REAL NOT NULL,
 PRIMARY KEY(contract_version,event_id,control_episode_id)
);
CREATE INDEX IF NOT EXISTS idx_transition_risk_event
 ON transition_event_risk_sets(contract_version,evidence_class,horizon,direction,event_id,is_case);
CREATE INDEX IF NOT EXISTS idx_transition_registry_captured_at
 ON token_transition_registry_runs(contract_version,captured_at,run_id);
"""


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _minutes(after: str | datetime, before: str | datetime) -> float:
    after_time = _parse_time(after) if isinstance(after, str) else after
    before_time = _parse_time(before) if isinstance(before, str) else before
    return max(0.0, (after_time - before_time).total_seconds() / 60)


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _ensure_schema(connection: sqlite3.Connection) -> None:
    present = connection.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name IN "
        "('transition_feature_contracts','transition_feature_runs','transition_feature_observations',"
        "'transition_event_feature_paths','transition_event_risk_sets')"
    ).fetchone()[0]
    if present == 5:
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_transition_feature_decomposition "
            "ON transition_feature_observations(contract_version,horizon,decomposition_status)"
        )
        return
    connection.executescript(SCHEMA)
    connection.execute("PRAGMA optimize")


def ensure_transition_feature_schema(connection: sqlite3.Connection) -> None:
    _ensure_schema(connection)


def _ensure_contract(connection: sqlite3.Connection) -> sqlite3.Row:
    connection.row_factory = sqlite3.Row
    _ensure_schema(connection)
    registry = connection.execute(
        "SELECT * FROM token_transition_registry_contracts WHERE contract_version=?",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    if registry is None:
        raise RuntimeError("Phase 5 requires the active Phase 4 transition registry.")
    row = connection.execute(
        "SELECT * FROM transition_feature_contracts WHERE contract_version=?",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    if row is None:
        connection.execute(
            """INSERT INTO transition_feature_contracts(
            contract_version,feature_contract_version,registry_version,state_history_version,
            source_calculation_version,created_at,path_lags_json,mechanical_benchmark_lag_minutes,
            prospective_start_run_id,status) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                ACTIVE_CONTRACT_VERSION,FEATURE_CONTRACT_VERSION,TRANSITION_REGISTRY_VERSION,
                STATE_HISTORY_VERSION,CALCULATION_VERSION,datetime.now(timezone.utc).isoformat(),
                json.dumps(PATH_LAGS_MINUTES),MECHANICAL_BENCHMARK_LAG_MINUTES,
                registry["prospective_start_run_id"],"active",
            ),
        )
        row = connection.execute(
            "SELECT * FROM transition_feature_contracts WHERE contract_version=?",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()
    expected = (
        FEATURE_CONTRACT_VERSION,TRANSITION_REGISTRY_VERSION,STATE_HISTORY_VERSION,
        CALCULATION_VERSION,list(PATH_LAGS_MINUTES),MECHANICAL_BENCHMARK_LAG_MINUTES,
        registry["prospective_start_run_id"],"active",
    )
    actual = (
        row["feature_contract_version"],row["registry_version"],row["state_history_version"],
        row["source_calculation_version"],json.loads(row["path_lags_json"]),
        row["mechanical_benchmark_lag_minutes"],row["prospective_start_run_id"],row["status"],
    )
    if actual != expected:
        raise RuntimeError("Feature contract does not match the active event registry.")
    return row


def _endpoint_run(connection: sqlite3.Connection, target: datetime) -> sqlite3.Row | None:
    row = connection.execute(
        """SELECT run_id,captured_at FROM token_transition_registry_runs
        WHERE contract_version=? AND captured_at<=? ORDER BY captured_at DESC,run_id DESC LIMIT 1""",
        (ACTIVE_CONTRACT_VERSION,target.isoformat()),
    ).fetchone()
    if row is None or _minutes(target, row["captured_at"]) > MAX_CONTINUITY_GAP_MINUTES:
        return None
    return row


def _price_map(connection: sqlite3.Connection, run_id: int | None) -> dict[str, float]:
    if run_id is None:
        return {}
    return {
        row["cg_id"]: number
        for row in connection.execute("SELECT cg_id,price FROM internals_assets WHERE run_id=?",(run_id,))
        if (number := _finite(row["price"])) is not None and number > 0
    }


def _active_episode(connection: sqlite3.Connection, observation: sqlite3.Row) -> sqlite3.Row | None:
    return connection.execute(
        """SELECT * FROM token_transition_episodes WHERE contract_version=? AND cg_id=? AND horizon=?
        AND start_run_id<=? AND (end_run_id IS NULL OR end_run_id>?) ORDER BY start_run_id DESC LIMIT 1""",
        (ACTIVE_CONTRACT_VERSION,observation["cg_id"],observation["horizon"],observation["run_id"],observation["run_id"]),
    ).fetchone()


def _decomposition(
    *,
    observation: sqlite3.Row,
    asset: sqlite3.Row,
    prior_observation: sqlite3.Row | None,
    prior_asset: sqlite3.Row | None,
    current_endpoint_prices: dict[str,float],
    prior_endpoint_prices: dict[str,float],
) -> dict[str, Any]:
    current_change = _finite(observation["source_change"])
    if prior_observation is None or prior_asset is None or observation["continuity_status"] not in {"continued","state_changed"}:
        return {"status":"no_continuous_prior","rollingDelta":None,"entering":None,"expiring":None,"reconstructed":None,"reported":None,"residual":None}
    prior_change = _finite(prior_observation["source_change"])
    rolling_delta = current_change-prior_change if current_change is not None and prior_change is not None else None
    current_price = _finite(asset["price"]); prior_price = _finite(prior_asset["price"])
    old_current = current_endpoint_prices.get(observation["cg_id"])
    old_prior = prior_endpoint_prices.get(observation["cg_id"])
    if current_change is None or prior_change is None or current_change <= -100 or prior_change <= -100:
        return {"status":"missing_reported_return","rollingDelta":rolling_delta,"entering":None,"expiring":None,"reconstructed":None,"reported":None,"residual":None}
    if not current_price or not prior_price:
        return {"status":"missing_current_prices","rollingDelta":rolling_delta,"entering":None,"expiring":None,"reconstructed":None,"reported":None,"residual":None}
    if not old_current or not old_prior:
        return {"status":"missing_horizon_endpoints","rollingDelta":rolling_delta,"entering":None,"expiring":None,"reconstructed":None,"reported":None,"residual":None}
    entering = 100*math.log(current_price/prior_price)
    expiring = 100*math.log(old_current/old_prior)
    reconstructed = entering-expiring
    reported = 100*(math.log1p(current_change/100)-math.log1p(prior_change/100))
    return {
        "status":"available","rollingDelta":rolling_delta,"entering":entering,"expiring":expiring,
        "reconstructed":reconstructed,"reported":reported,"residual":reported-reconstructed,
    }


def _insert_feature_observations(connection: sqlite3.Connection, run_id: int) -> int:
    observations = connection.execute(
        "SELECT * FROM token_state_observations WHERE contract_version=? AND run_id=? ORDER BY universe_rank,horizon",
        (ACTIVE_CONTRACT_VERSION,run_id),
    ).fetchall()
    if not observations:
        raise RuntimeError(f"Feature run {run_id} has no state observations.")
    run = connection.execute(
        "SELECT * FROM token_transition_registry_runs WHERE contract_version=? AND run_id=?",
        (ACTIVE_CONTRACT_VERSION,run_id),
    ).fetchone()
    previous_run = connection.execute(
        "SELECT run_id,captured_at FROM token_transition_registry_runs WHERE contract_version=? AND run_id<? ORDER BY run_id DESC LIMIT 1",
        (ACTIVE_CONTRACT_VERSION,run_id),
    ).fetchone()
    assets = {row["cg_id"]:row for row in connection.execute("SELECT * FROM internals_assets WHERE run_id=?",(run_id,))}
    prior_assets = _price_asset_rows(connection, previous_run["run_id"] if previous_run else None)
    prior_states = {
        (row["cg_id"],row["horizon"]):row
        for row in connection.execute(
            "SELECT * FROM token_state_observations WHERE contract_version=? AND run_id=?",
            (ACTIVE_CONTRACT_VERSION,previous_run["run_id"] if previous_run else -1),
        )
    }
    captured = _parse_time(run["captured_at"])
    prior_captured = _parse_time(previous_run["captured_at"]) if previous_run else None
    endpoint_maps: dict[str, tuple[dict[str,float],dict[str,float]]] = {}
    for horizon, minutes in HORIZON_MINUTES.items():
        current_endpoint = _endpoint_run(connection,captured-timedelta(minutes=minutes))
        prior_endpoint = _endpoint_run(connection,prior_captured-timedelta(minutes=minutes)) if prior_captured else None
        endpoint_maps[horizon] = (
            _price_map(connection,current_endpoint["run_id"] if current_endpoint else None),
            _price_map(connection,prior_endpoint["run_id"] if prior_endpoint else None),
        )
    inserted = 0
    for observation in observations:
        asset = assets.get(observation["cg_id"])
        if asset is None:
            raise RuntimeError(f"State observation {run_id}/{observation['cg_id']} has no source asset row.")
        episode = _active_episode(connection,observation)
        episode_count = episode_exposure = episode_calendar = None
        if episode is not None:
            prior_feature = connection.execute(
                """SELECT * FROM transition_feature_observations WHERE contract_version=? AND open_episode_id=?
                AND run_id<? ORDER BY run_id DESC LIMIT 1""",
                (ACTIVE_CONTRACT_VERSION,episode["id"],run_id),
            ).fetchone()
            if prior_feature is None:
                episode_count,episode_exposure = 1,0.0
            else:
                gap = _minutes(observation["captured_at"],prior_feature["captured_at"])
                if gap > MAX_CONTINUITY_GAP_MINUTES:
                    raise RuntimeError(f"Episode {episode['id']} crosses an unobserved provider gap.")
                episode_count = int(prior_feature["episode_observed_snapshot_count"])+1
                episode_exposure = float(prior_feature["episode_observed_exposure_minutes"])+gap
            episode_calendar = _minutes(observation["captured_at"],episode["start_at"])
        current_endpoints,prior_endpoints = endpoint_maps[observation["horizon"]]
        decomposition = _decomposition(
            observation=observation,asset=asset,
            prior_observation=prior_states.get((observation["cg_id"],observation["horizon"])),
            prior_asset=prior_assets.get(observation["cg_id"]),
            current_endpoint_prices=current_endpoints,prior_endpoint_prices=prior_endpoints,
        )
        source_change = _finite(observation["source_change"])
        connection.execute(
            """INSERT INTO transition_feature_observations(
            contract_version,feature_contract_version,evidence_class,run_id,captured_at,cg_id,symbol,horizon,
            column_state,source_change,distance_to_zero,open_episode_id,episode_direction,episode_start_run_id,
            episode_start_at,episode_observed_snapshot_count,episode_observed_exposure_minutes,
            episode_calendar_elapsed_minutes,universe_rank,price,change_1h,change_24h,change_7d,market_cap,cg_volume,
            binance_quote_volume,binance_trades,hl_volume,hl_open_interest,hl_funding,hl_premium,
            rolling_return_delta_pp,entering_log_move_pct,expiring_log_move_pct,reconstructed_log_delta_pct,
            reported_log_delta_pct,decomposition_residual_pct,decomposition_status,market_features_json)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                ACTIVE_CONTRACT_VERSION,FEATURE_CONTRACT_VERSION,observation["evidence_class"],run_id,
                observation["captured_at"],observation["cg_id"],observation["symbol"],observation["horizon"],
                observation["column_state"],source_change,abs(source_change) if source_change is not None else None,
                episode["id"] if episode else None,episode["direction"] if episode else None,
                episode["start_run_id"] if episode else None,episode["start_at"] if episode else None,
                episode_count,episode_exposure,episode_calendar,observation["universe_rank"],_finite(asset["price"]),
                _finite(asset["change_1h"]),_finite(asset["change_24h"]),_finite(asset["change_7d"]),
                _finite(asset["market_cap"]),_finite(asset["cg_volume"]),_finite(asset["binance_quote_volume"]),
                _finite(asset["binance_trades"]),_finite(asset["hl_volume"]),_finite(asset["hl_open_interest"]),
                _finite(asset["hl_funding"]),_finite(asset["hl_premium"]),decomposition["rollingDelta"],
                decomposition["entering"],decomposition["expiring"],decomposition["reconstructed"],
                decomposition["reported"],decomposition["residual"],decomposition["status"],"{}",
            ),
        )
        inserted += 1
    return inserted


def _price_asset_rows(connection: sqlite3.Connection, run_id: int | None) -> dict[str,sqlite3.Row]:
    if run_id is None:
        return {}
    return {row["cg_id"]:row for row in connection.execute("SELECT * FROM internals_assets WHERE run_id=?",(run_id,))}


def _build_event_paths(connection: sqlite3.Connection, event: sqlite3.Row) -> int:
    inserted = 0
    event_time = _parse_time(event["event_at"])
    start_time = _parse_time(event["start_at"])
    for lag in PATH_LAGS_MINUTES:
        target = event_time-timedelta(minutes=lag)
        feature = None
        status = "before_episode_start" if target < start_time else "no_observation_within_tolerance"
        if target >= start_time:
            candidate = connection.execute(
                """SELECT * FROM transition_feature_observations WHERE contract_version=? AND open_episode_id=?
                AND captured_at<=? ORDER BY captured_at DESC,run_id DESC LIMIT 1""",
                (ACTIVE_CONTRACT_VERSION,event["episode_id"],target.isoformat()),
            ).fetchone()
            if candidate is not None and _minutes(target,candidate["captured_at"]) <= MAX_CONTINUITY_GAP_MINUTES:
                feature,status = candidate,"available"
        mechanical = lag == MECHANICAL_BENCHMARK_LAG_MINUTES
        connection.execute(
            """INSERT INTO transition_event_feature_paths(
            contract_version,feature_contract_version,event_id,evidence_class,horizon,direction,lag_minutes,
            target_at,feature_run_id,feature_at,target_age_minutes,path_status,mechanical_boundary_benchmark,candidate_eligible)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                ACTIVE_CONTRACT_VERSION,FEATURE_CONTRACT_VERSION,event["id"],event["evidence_class"],
                event["horizon"],event["direction"],lag,target.isoformat(),feature["run_id"] if feature else None,
                feature["captured_at"] if feature else None,_minutes(target,feature["captured_at"]) if feature else None,
                status,1 if mechanical else 0,1 if status=="available" and not mechanical else 0,
            ),
        )
        inserted += 1
    return inserted


def _build_risk_set(connection: sqlite3.Connection, event: sqlite3.Row) -> int:
    case = connection.execute(
        """SELECT * FROM transition_feature_observations WHERE contract_version=? AND run_id=?
        AND open_episode_id=? AND horizon=?""",
        (ACTIVE_CONTRACT_VERSION,event["prior_observed_run_id"],event["episode_id"],event["horizon"]),
    ).fetchone()
    if case is None:
        raise RuntimeError(f"Event {event['id']} has no last-pre-event case feature.")
    controls = connection.execute(
        """SELECT * FROM transition_feature_observations WHERE contract_version=? AND evidence_class=?
        AND run_id=? AND horizon=? AND episode_direction=? AND open_episode_id IS NOT NULL ORDER BY universe_rank""",
        (ACTIVE_CONTRACT_VERSION,event["evidence_class"],event["prior_observed_run_id"],event["horizon"],event["direction"]),
    ).fetchall()
    if sum(row["open_episode_id"]==event["episode_id"] for row in controls) != 1:
        raise RuntimeError(f"Event {event['id']} risk set does not contain exactly one case.")
    for control in controls:
        if control["source_change"] is None or control["distance_to_zero"] is None:
            raise RuntimeError(f"Event {event['id']} contains an ineligible missing-value control.")
        connection.execute(
            """INSERT INTO transition_event_risk_sets(
            contract_version,feature_contract_version,event_id,evidence_class,anchor_run_id,anchor_at,horizon,
            direction,control_episode_id,control_cg_id,control_symbol,feature_run_id,is_case,source_change,
            distance_to_zero,column_state,episode_observed_snapshot_count,episode_observed_exposure_minutes,
            episode_calendar_elapsed_minutes) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                ACTIVE_CONTRACT_VERSION,FEATURE_CONTRACT_VERSION,event["id"],event["evidence_class"],
                event["prior_observed_run_id"],event["prior_observed_at"],event["horizon"],event["direction"],
                control["open_episode_id"],control["cg_id"],control["symbol"],control["run_id"],
                1 if control["open_episode_id"]==event["episode_id"] else 0,control["source_change"],
                control["distance_to_zero"],control["column_state"],control["episode_observed_snapshot_count"],
                control["episode_observed_exposure_minutes"],control["episode_calendar_elapsed_minutes"],
            ),
        )
    return len(controls)


def record_transition_feature_run(connection: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    """Build feature observations, paths and risk sets without using post-event information."""
    connection.row_factory = sqlite3.Row
    _ensure_contract(connection)
    registry_run = connection.execute(
        "SELECT * FROM token_transition_registry_runs WHERE contract_version=? AND run_id=?",
        (ACTIVE_CONTRACT_VERSION,run_id),
    ).fetchone()
    if registry_run is None:
        raise RuntimeError(f"Feature run {run_id} requires its Phase 4 registry run first.")
    existing = connection.execute(
        "SELECT * FROM transition_feature_runs WHERE contract_version=? AND run_id=?",
        (ACTIVE_CONTRACT_VERSION,run_id),
    ).fetchone()
    if existing is not None:
        return {"runId":run_id,"features":existing["feature_observations"],"events":existing["events_processed"],"status":"already_recorded"}
    later = connection.execute(
        "SELECT MIN(run_id) FROM transition_feature_runs WHERE contract_version=? AND run_id>?",
        (ACTIVE_CONTRACT_VERSION,run_id),
    ).fetchone()[0]
    if later is not None:
        raise RuntimeError(f"Feature run {run_id} cannot be inserted after later run {later}.")
    missing_prior = connection.execute(
        """SELECT r.run_id FROM token_transition_registry_runs r LEFT JOIN transition_feature_runs f
        ON f.contract_version=r.contract_version AND f.run_id=r.run_id
        WHERE r.contract_version=? AND r.run_id<? AND f.run_id IS NULL ORDER BY r.run_id""",
        (ACTIVE_CONTRACT_VERSION,run_id),
    ).fetchall()
    for prior in missing_prior:
        record_transition_feature_run(connection,int(prior["run_id"]))
    features = _insert_feature_observations(connection,run_id)
    events = connection.execute(
        "SELECT * FROM token_transition_events WHERE contract_version=? AND event_run_id=? ORDER BY id",
        (ACTIVE_CONTRACT_VERSION,run_id),
    ).fetchall()
    path_rows=risk_rows=0
    for event in events:
        path_rows += _build_event_paths(connection,event)
        risk_rows += _build_risk_set(connection,event)
    connection.execute(
        """INSERT INTO transition_feature_runs(
        contract_version,feature_contract_version,evidence_class,run_id,captured_at,state_observations,
        feature_observations,events_processed,path_rows,risk_set_rows) VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (
            ACTIVE_CONTRACT_VERSION,FEATURE_CONTRACT_VERSION,registry_run["evidence_class"],run_id,
            registry_run["captured_at"],registry_run["state_observations"],features,len(events),path_rows,risk_rows,
        ),
    )
    return {"runId":run_id,"features":features,"events":len(events),"paths":path_rows,"riskSetRows":risk_rows,"status":"recorded"}


def backfill_transition_features(path: str | Path) -> dict[str, Any]:
    connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row
    try:
        _ensure_contract(connection)
        runs=connection.execute(
            "SELECT run_id FROM token_transition_registry_runs WHERE contract_version=? ORDER BY run_id",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchall()
        recorded=features=events=paths=risk_rows=0
        for row in runs:
            result=record_transition_feature_run(connection,int(row["run_id"]))
            if result["status"]=="recorded":
                recorded+=1; features+=result["features"]; events+=result["events"]
                paths+=result["paths"]; risk_rows+=result["riskSetRows"]
        # Cross-sectional context already has one normalized source row per
        # run in market_feature_snapshots. Remove old duplicated JSON payloads
        # from per-token rows while retaining the run_id join key.
        normalized_context_rows=connection.execute(
            "UPDATE transition_feature_observations SET market_features_json='{}' WHERE length(market_features_json)>2"
        ).rowcount
        connection.commit()
        return {"status":"complete","contractVersion":ACTIVE_CONTRACT_VERSION,"featureContractVersion":FEATURE_CONTRACT_VERSION,"registryRuns":len(runs),"newlyRecordedRuns":recorded,"newFeatureObservations":features,"eventsAttached":events,"newPathRows":paths,"newRiskSetRows":risk_rows,"normalizedContextRows":normalized_context_rows}
    except Exception:
        connection.rollback(); raise
    finally:
        connection.close()


def transition_feature_summary(path: str | Path, *, full_integrity: bool = False) -> dict[str,Any]:
    connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row
    try:
        _ensure_schema(connection)
        contract=connection.execute("SELECT * FROM transition_feature_contracts WHERE contract_version=?",(ACTIVE_CONTRACT_VERSION,)).fetchone()
        if contract is None:
            return {"status":"not_installed","contractVersion":ACTIVE_CONTRACT_VERSION,"featureContractVersion":FEATURE_CONTRACT_VERSION}
        registry=connection.execute("SELECT COUNT(*),MAX(run_id),COALESCE(SUM(state_observations),0) FROM token_transition_registry_runs WHERE contract_version=?",(ACTIVE_CONTRACT_VERSION,)).fetchone()
        feature_runs=connection.execute("SELECT COUNT(*),MAX(run_id),COALESCE(SUM(feature_observations),0),COALESCE(SUM(events_processed),0),COALESCE(SUM(path_rows),0),COALESCE(SUM(risk_set_rows),0) FROM transition_feature_runs WHERE contract_version=?",(ACTIVE_CONTRACT_VERSION,)).fetchone()
        event_total=connection.execute("SELECT COUNT(*) FROM token_transition_events WHERE contract_version=?",(ACTIVE_CONTRACT_VERSION,)).fetchone()[0]
        path_expected=event_total*len(PATH_LAGS_MINUTES)
        path_counts={row[0]:{"available":row[1],"missing":row[2]} for row in connection.execute("SELECT lag_minutes,SUM(path_status='available'),SUM(path_status!='available') FROM transition_event_feature_paths WHERE contract_version=? GROUP BY lag_minutes ORDER BY lag_minutes",(ACTIVE_CONTRACT_VERSION,))}
        decomposition={}
        for row in connection.execute("SELECT horizon,decomposition_status,COUNT(*) FROM transition_feature_observations WHERE contract_version=? GROUP BY horizon,decomposition_status",(ACTIVE_CONTRACT_VERSION,)):
            decomposition.setdefault(row[0],{})[row[1]]=row[2]
        events_with_risk=feature_runs[3]
        audit_floor=0 if full_integrity else max(0,connection.execute("SELECT COALESCE(MAX(id),0) FROM token_transition_events WHERE contract_version=?",(ACTIVE_CONTRACT_VERSION,)).fetchone()[0]-100)
        bad_case_sets=connection.execute("SELECT COUNT(*) FROM (SELECT event_id,SUM(is_case) cases FROM transition_event_risk_sets WHERE contract_version=? AND event_id>? GROUP BY event_id HAVING cases!=1)",(ACTIVE_CONTRACT_VERSION,audit_floor)).fetchone()[0]
        risk_mismatches=connection.execute("""SELECT COUNT(*) FROM transition_event_risk_sets r JOIN transition_feature_observations f ON f.contract_version=r.contract_version AND f.run_id=r.feature_run_id AND f.cg_id=r.control_cg_id AND f.horizon=r.horizon WHERE r.contract_version=? AND r.event_id>? AND (r.anchor_run_id!=f.run_id OR r.control_episode_id!=f.open_episode_id OR r.evidence_class!=f.evidence_class OR r.direction!=f.episode_direction)""",(ACTIVE_CONTRACT_VERSION,audit_floor)).fetchone()[0]
        lookahead=connection.execute("SELECT COUNT(*) FROM transition_event_feature_paths p JOIN token_transition_events e ON e.id=p.event_id WHERE p.contract_version=? AND p.event_id>? AND p.path_status='available' AND (p.feature_at>p.target_at OR p.feature_at>=e.event_at)",(ACTIVE_CONTRACT_VERSION,audit_floor)).fetchone()[0]
        episode_mismatch=connection.execute("""SELECT COUNT(*) FROM transition_event_feature_paths p JOIN token_transition_events e ON e.id=p.event_id JOIN transition_feature_observations f ON f.contract_version=p.contract_version AND f.run_id=p.feature_run_id AND f.cg_id=e.cg_id AND f.horizon=e.horizon WHERE p.contract_version=? AND p.event_id>? AND p.path_status='available' AND f.open_episode_id!=e.episode_id""",(ACTIVE_CONTRACT_VERSION,audit_floor)).fetchone()[0]
        mechanical_errors=connection.execute("SELECT COUNT(*) FROM transition_event_feature_paths WHERE contract_version=? AND event_id>? AND ((lag_minutes=? AND mechanical_boundary_benchmark!=1) OR (lag_minutes!=? AND mechanical_boundary_benchmark!=0) OR (mechanical_boundary_benchmark=1 AND candidate_eligible=1))",(ACTIVE_CONTRACT_VERSION,audit_floor,MECHANICAL_BENCHMARK_LAG_MINUTES,MECHANICAL_BENCHMARK_LAG_MINUTES)).fetchone()[0]
        complete=(registry[0]==feature_runs[0] and registry[1]==feature_runs[1] and registry[2]==feature_runs[2] and event_total==feature_runs[3] and path_expected==feature_runs[4] and events_with_risk==event_total and bad_case_sets==0 and risk_mismatches==0 and lookahead==0 and episode_mismatch==0 and mechanical_errors==0)
        return {"status":"live" if complete else "incomplete","contractVersion":contract["contract_version"],"featureContractVersion":contract["feature_contract_version"],"registryVersion":contract["registry_version"],"pathLagsMinutes":json.loads(contract["path_lags_json"]),"mechanicalBenchmarkLagMinutes":contract["mechanical_benchmark_lag_minutes"],"registryRuns":registry[0],"processedRuns":feature_runs[0],"featureObservations":feature_runs[2],"eventsAttached":feature_runs[3],"pathRows":feature_runs[4],"riskSetRows":feature_runs[5],"eventsWithRiskSets":events_with_risk,"pathAvailability":path_counts,"decompositionCoverage":decomposition,"integrity":{"registryRunsCovered":complete,"latestRegistryRunId":registry[1],"latestFeatureRunId":feature_runs[1],"featureObservationCountMatches":registry[2]==feature_runs[2],"eventCoverageMatches":event_total==feature_runs[3],"pathCoverageMatches":path_expected==feature_runs[4],"auditScope":"all events" if full_integrity else "latest 100 events plus transactional insertion guards","eventsWithoutExactlyOneCase":bad_case_sets,"riskSetMismatches":risk_mismatches,"lookaheadViolations":lookahead,"episodePathMismatches":episode_mismatch,"mechanicalBenchmarkErrors":mechanical_errors,"researchBoundary":"Feature attachment and matched controls are available. Pattern search, multiple-testing control and validation remain Phase 6."}}
    finally:
        connection.close()

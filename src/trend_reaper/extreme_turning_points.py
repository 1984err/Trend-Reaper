from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .market_internals import CALCULATION_VERSION
from .research_archive import ACTIVE_CONTRACT_VERSION


STATE_VERSION = "extreme-membership-state-v1"
REGISTRY_VERSION = "extreme-turning-point-registry-v1"
RANK_LINEAGE_VERSION = "extreme-rank-lineage-v1"
INFERENCE_MATURITY_VERSION = "extreme-inference-maturity-v1"
CANDIDATE_FEATURE_READINESS_VERSION = "extreme-candidate-feature-readiness-v1"
PRE_EXIT_PATH_VERSION = "extreme-pre-exit-path-v1"
HORIZONS = {"24h": "change_24h", "7d": "change_7d"}
EXTREME_SIZE = 30
MIN_24H_VOLUME_USD = 50_000.0
MAX_CONTINUITY_GAP_MINUTES = 22.5
MATURITY_BLOCK_HOURS = 6
MIN_CONFIRMED_EPISODES_PER_STRATUM = 20
MIN_RELAPSED_EPISODES_PER_STRATUM = 20
MIN_EFFECTIVE_CLUSTERS_PER_STRATUM = 20
PRE_EXIT_LAG_HOURS = (1, 6, 24, 72)
PRE_EXIT_MATCH_TOLERANCE_MINUTES = 22.5


SCHEMA = """
CREATE TABLE IF NOT EXISTS extreme_research_contracts(
 contract_version TEXT PRIMARY KEY,
 state_version TEXT NOT NULL,
 registry_version TEXT NOT NULL,
 source_calculation_version TEXT NOT NULL,
 universe_definition TEXT NOT NULL,
 extreme_size INTEGER NOT NULL,
 minimum_24h_volume_usd REAL NOT NULL,
 created_at TEXT NOT NULL,
 prospective_start_run_id INTEGER NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('active','archived'))
);
CREATE TABLE IF NOT EXISTS extreme_rank_lineage_contracts(
 contract_version TEXT PRIMARY KEY,
 rank_lineage_version TEXT NOT NULL,
 provider_rank_definition TEXT NOT NULL,
 eligible_ordinal_definition TEXT NOT NULL,
 tie_key_json TEXT NOT NULL,
 created_at TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('active','archived'))
);
CREATE TABLE IF NOT EXISTS extreme_inference_maturity_contracts(
 contract_version TEXT PRIMARY KEY,
 maturity_version TEXT NOT NULL,
 market_time_block_hours INTEGER NOT NULL,
 minimum_confirmed_episodes INTEGER NOT NULL,
 minimum_relapsed_episodes INTEGER NOT NULL,
 minimum_effective_clusters INTEGER NOT NULL,
 created_at TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('active','archived'))
);
CREATE TABLE IF NOT EXISTS extreme_candidate_feature_contracts(
 contract_version TEXT PRIMARY KEY,
 feature_readiness_version TEXT NOT NULL,
 feature_columns_json TEXT NOT NULL,
 population_policy TEXT NOT NULL,
 missing_value_policy TEXT NOT NULL,
 created_at TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('active','archived'))
);
CREATE TABLE IF NOT EXISTS extreme_pre_exit_path_contracts(
 contract_version TEXT PRIMARY KEY,
 path_version TEXT NOT NULL,
 lag_hours_json TEXT NOT NULL,
 match_tolerance_minutes REAL NOT NULL,
 same_episode_required INTEGER NOT NULL CHECK(same_episode_required=1),
 origin_membership_required INTEGER NOT NULL CHECK(origin_membership_required=1),
 outcome_columns_forbidden INTEGER NOT NULL CHECK(outcome_columns_forbidden=1),
 created_at TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('active','archived'))
);
CREATE TABLE IF NOT EXISTS extreme_state_runs(
 contract_version TEXT NOT NULL,
 run_id INTEGER NOT NULL,
 captured_at TEXT NOT NULL,
 evidence_class TEXT NOT NULL CHECK(evidence_class='prospective'),
 eligible_assets INTEGER NOT NULL,
 observations INTEGER NOT NULL,
 winner_24h INTEGER NOT NULL,
 loser_24h INTEGER NOT NULL,
 winner_7d INTEGER NOT NULL,
 loser_7d INTEGER NOT NULL,
 PRIMARY KEY(contract_version,run_id)
);
CREATE TABLE IF NOT EXISTS extreme_state_observations(
 contract_version TEXT NOT NULL,
 run_id INTEGER NOT NULL,
 captured_at TEXT NOT NULL,
 evidence_class TEXT NOT NULL CHECK(evidence_class='prospective'),
 cg_id TEXT NOT NULL,
 symbol TEXT NOT NULL,
 horizon TEXT NOT NULL CHECK(horizon IN ('24h','7d')),
 membership TEXT NOT NULL CHECK(membership IN ('winner','loser','middle','missing')),
 source_change REAL,
 side_rank INTEGER,
 universe_rank INTEGER NOT NULL,
 market_cap_rank INTEGER,
 cg_volume REAL,
 PRIMARY KEY(contract_version,run_id,cg_id,horizon)
);
CREATE INDEX IF NOT EXISTS idx_extreme_state_asset_history
 ON extreme_state_observations(contract_version,cg_id,horizon,run_id);
CREATE INDEX IF NOT EXISTS idx_extreme_state_membership
 ON extreme_state_observations(contract_version,run_id,horizon,membership,side_rank);
CREATE TABLE IF NOT EXISTS extreme_origin_episodes(
 id INTEGER PRIMARY KEY,
 contract_version TEXT NOT NULL,
 evidence_class TEXT NOT NULL CHECK(evidence_class='prospective'),
 cg_id TEXT NOT NULL,
 symbol TEXT NOT NULL,
 horizon TEXT NOT NULL CHECK(horizon IN ('24h','7d')),
 origin_side TEXT NOT NULL CHECK(origin_side IN ('winner','loser')),
 start_run_id INTEGER NOT NULL,
 start_at TEXT NOT NULL,
 start_change REAL NOT NULL,
 start_side_rank INTEGER NOT NULL,
 last_run_id INTEGER NOT NULL,
 last_at TEXT NOT NULL,
 last_membership TEXT NOT NULL CHECK(last_membership IN ('winner','loser','middle')),
 last_change REAL NOT NULL,
 last_side_rank INTEGER,
 observed_snapshots INTEGER NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('open','confirmed','censored')),
 end_run_id INTEGER,
 end_at TEXT,
 end_reason TEXT,
 UNIQUE(contract_version,cg_id,horizon,start_run_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_extreme_open_episode
 ON extreme_origin_episodes(contract_version,cg_id,horizon) WHERE status='open';
CREATE TABLE IF NOT EXISTS extreme_turning_attempts(
 id INTEGER PRIMARY KEY,
 contract_version TEXT NOT NULL,
 episode_id INTEGER NOT NULL,
 evidence_class TEXT NOT NULL CHECK(evidence_class='prospective'),
 cg_id TEXT NOT NULL,
 symbol TEXT NOT NULL,
 horizon TEXT NOT NULL CHECK(horizon IN ('24h','7d')),
 origin_side TEXT NOT NULL CHECK(origin_side IN ('winner','loser')),
 exit_run_id INTEGER NOT NULL,
 exit_at TEXT NOT NULL,
 exit_membership TEXT NOT NULL CHECK(exit_membership IN ('middle','winner','loser')),
 exit_change REAL NOT NULL,
 prior_side_rank INTEGER NOT NULL,
 exit_universe_rank INTEGER NOT NULL,
 exit_eligible_ordinal INTEGER,
 exit_provider_market_cap_rank INTEGER,
 status TEXT NOT NULL CHECK(status IN ('pending','confirmed','relapsed','censored')),
 outcome_run_id INTEGER,
 outcome_at TEXT,
 outcome_membership TEXT,
 outcome_change REAL,
 elapsed_minutes REAL,
 UNIQUE(contract_version,episode_id,exit_run_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_extreme_pending_attempt
 ON extreme_turning_attempts(contract_version,episode_id) WHERE status='pending';
CREATE INDEX IF NOT EXISTS idx_extreme_attempt_outcome
 ON extreme_turning_attempts(contract_version,horizon,origin_side,status,exit_run_id);
CREATE TABLE IF NOT EXISTS extreme_candidate_risk_sets(
 contract_version TEXT NOT NULL, attempt_id INTEGER NOT NULL,
 candidate_exit_run_id INTEGER NOT NULL, anchor_run_id INTEGER NOT NULL, anchor_at TEXT NOT NULL,
 horizon TEXT NOT NULL CHECK(horizon IN ('24h','7d')),
 origin_side TEXT NOT NULL CHECK(origin_side IN ('winner','loser')),
 control_episode_id INTEGER NOT NULL, cg_id TEXT NOT NULL, symbol TEXT NOT NULL,
 source_change REAL NOT NULL, side_rank INTEGER NOT NULL, universe_rank INTEGER NOT NULL,
 eligible_ordinal INTEGER, provider_market_cap_rank INTEGER,
 is_case INTEGER NOT NULL CHECK(is_case IN (0,1)), source_payload_json TEXT NOT NULL,
 PRIMARY KEY(contract_version,attempt_id,cg_id)
);
CREATE INDEX IF NOT EXISTS idx_extreme_risk_set_attempt
 ON extreme_candidate_risk_sets(contract_version,attempt_id,is_case);
CREATE TABLE IF NOT EXISTS extreme_pre_exit_paths(
 contract_version TEXT NOT NULL,
 path_version TEXT NOT NULL,
 attempt_id INTEGER NOT NULL,
 cg_id TEXT NOT NULL,
 horizon TEXT NOT NULL CHECK(horizon IN ('24h','7d')),
 origin_side TEXT NOT NULL CHECK(origin_side IN ('winner','loser')),
 is_case INTEGER NOT NULL CHECK(is_case IN (0,1)),
 control_episode_id INTEGER NOT NULL,
 candidate_exit_run_id INTEGER NOT NULL,
 candidate_exit_at TEXT NOT NULL,
 anchor_run_id INTEGER NOT NULL,
 anchor_at TEXT NOT NULL,
 lag_hours INTEGER NOT NULL,
 target_at TEXT NOT NULL,
 matched_run_id INTEGER,
 matched_at TEXT,
 actual_lag_minutes REAL,
 target_error_minutes REAL,
 availability TEXT NOT NULL CHECK(availability IN ('matched','unavailable')),
 missing_reason TEXT,
 anchor_source_change REAL NOT NULL,
 lag_source_change REAL,
 source_change_delta_pp REAL,
 anchor_side_rank INTEGER NOT NULL,
 lag_side_rank INTEGER,
 side_rank_delta INTEGER,
 anchor_provider_market_cap_rank INTEGER NOT NULL,
 lag_provider_market_cap_rank INTEGER,
 provider_rank_delta INTEGER,
 price_move_pct REAL,
 cg_volume_log_ratio REAL,
 binance_quote_volume_log_ratio REAL,
 binance_trades_log_ratio REAL,
 hl_volume_log_ratio REAL,
 hl_open_interest_log_ratio REAL,
 funding_delta REAL,
 premium_delta REAL,
 anchor_has_binance INTEGER NOT NULL CHECK(anchor_has_binance IN (0,1)),
 lag_has_binance INTEGER,
 anchor_has_hyperliquid INTEGER NOT NULL CHECK(anchor_has_hyperliquid IN (0,1)),
 lag_has_hyperliquid INTEGER,
 PRIMARY KEY(contract_version,attempt_id,cg_id,lag_hours)
);
CREATE INDEX IF NOT EXISTS idx_extreme_pre_exit_path_lag
 ON extreme_pre_exit_paths(contract_version,horizon,origin_side,lag_hours,availability,is_case);
CREATE TABLE IF NOT EXISTS extreme_ledger_run_audits(
 contract_version TEXT NOT NULL, run_id INTEGER NOT NULL, audited_at TEXT NOT NULL,
 eligible_assets INTEGER NOT NULL, membership_checks INTEGER NOT NULL,
 membership_mismatches INTEGER NOT NULL, count_mismatches INTEGER NOT NULL,
 boundary_json TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('passed','failed')),
 PRIMARY KEY(contract_version,run_id)
);
"""

FEATURE_LEDGER_VIEW = """
DROP VIEW IF EXISTS extreme_feature_ledger;
CREATE VIEW extreme_feature_ledger AS
SELECT o.contract_version,o.run_id,o.captured_at,o.evidence_class,o.cg_id,o.symbol,
       o.horizon,o.membership,o.source_change,o.side_rank,
       o.universe_rank,o.market_cap_rank,
       o.universe_rank AS eligible_ordinal,
       o.market_cap_rank AS provider_market_cap_rank,
       o.cg_volume,
       a.price,a.change_1h,a.change_24h,a.change_7d,a.market_cap,
       a.cg_high_24h,a.cg_low_24h,a.cg_price_change_24h,
       a.cg_market_cap_change_24h,a.cg_market_cap_change_pct_24h,
       a.binance_symbol,a.binance_price,a.binance_quote_volume,a.binance_trades,
       a.binance_price_change_pct,a.binance_weighted_avg_price,a.binance_open_price,
       a.binance_high_price,a.binance_low_price,a.binance_base_volume,
       a.binance_bid_price,a.binance_ask_price,
       a.hl_coin,a.hl_price,a.hl_mid_price,a.hl_previous_day_price,a.hl_volume,
       a.hl_open_interest,a.hl_funding,a.hl_premium,a.hl_max_leverage,
       a.source_payload_json
FROM extreme_state_observations o
JOIN internals_assets a ON a.run_id=o.run_id AND a.cg_id=o.cg_id;
"""

CANDIDATE_FEATURE_COLUMNS = (
    "market_cap", "cg_volume", "cg_high_24h", "cg_low_24h", "cg_market_cap_change_pct_24h",
    "binance_symbol", "binance_quote_volume", "binance_trades", "binance_bid_price", "binance_ask_price",
    "hl_coin", "hl_volume", "hl_open_interest", "hl_funding", "hl_premium",
)

CANDIDATE_FEATURE_VIEW = """
DROP VIEW IF EXISTS extreme_candidate_feature_ledger;
CREATE VIEW extreme_candidate_feature_ledger AS
SELECT r.contract_version,r.attempt_id,r.candidate_exit_run_id,r.anchor_run_id,r.anchor_at,
       r.horizon,r.origin_side,r.control_episode_id,r.cg_id,r.symbol,r.source_change,r.side_rank,
       r.eligible_ordinal,r.provider_market_cap_rank,r.is_case,
       a.captured_at AS source_observation_at,a.price,a.change_1h,a.change_24h,a.change_7d,
       a.market_cap,a.cg_volume,a.cg_high_24h,a.cg_low_24h,a.cg_price_change_24h,
       a.cg_market_cap_change_24h,a.cg_market_cap_change_pct_24h,
       a.binance_symbol,a.binance_price,a.binance_quote_volume,a.binance_trades,
       a.binance_price_change_pct,a.binance_weighted_avg_price,a.binance_open_price,
       a.binance_high_price,a.binance_low_price,a.binance_base_volume,a.binance_bid_price,a.binance_ask_price,
       a.hl_coin,a.hl_price,a.hl_mid_price,a.hl_previous_day_price,a.hl_volume,a.hl_open_interest,
       a.hl_funding,a.hl_premium,a.hl_max_leverage,
       CASE WHEN a.binance_symbol IS NULL THEN 0 ELSE 1 END AS has_binance,
       CASE WHEN a.hl_coin IS NULL THEN 0 ELSE 1 END AS has_hyperliquid,
       a.source_payload_json
FROM extreme_candidate_risk_sets r
LEFT JOIN internals_assets a ON a.run_id=r.anchor_run_id AND a.cg_id=r.cg_id;
"""


def _parse(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result.astimezone(timezone.utc)


def _minutes(after: str, before: str) -> float:
    return max(0.0, (_parse(after) - _parse(before)).total_seconds() / 60.0)


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _provider_market_cap_rank(row: sqlite3.Row | dict[str, Any]) -> int:
    rank = row["market_cap_rank"]
    if rank is None:
        raise RuntimeError("Eligible extreme-list row is missing its CoinGecko provider market-cap rank.")
    return int(rank)


def ensure_extreme_research_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA)
    episode_columns = {row[1] for row in connection.execute("PRAGMA table_info(extreme_origin_episodes)")}
    if "last_side_rank" not in episode_columns:
        connection.execute("ALTER TABLE extreme_origin_episodes ADD COLUMN last_side_rank INTEGER")
        connection.execute("UPDATE extreme_origin_episodes SET last_side_rank=start_side_rank WHERE last_side_rank IS NULL")
    attempt_columns = {row[1] for row in connection.execute("PRAGMA table_info(extreme_turning_attempts)")}
    if "exit_eligible_ordinal" not in attempt_columns:
        connection.execute("ALTER TABLE extreme_turning_attempts ADD COLUMN exit_eligible_ordinal INTEGER")
    if "exit_provider_market_cap_rank" not in attempt_columns:
        connection.execute("ALTER TABLE extreme_turning_attempts ADD COLUMN exit_provider_market_cap_rank INTEGER")
    risk_columns = {row[1] for row in connection.execute("PRAGMA table_info(extreme_candidate_risk_sets)")}
    if "eligible_ordinal" not in risk_columns:
        connection.execute("ALTER TABLE extreme_candidate_risk_sets ADD COLUMN eligible_ordinal INTEGER")
    if "provider_market_cap_rank" not in risk_columns:
        connection.execute("ALTER TABLE extreme_candidate_risk_sets ADD COLUMN provider_market_cap_rank INTEGER")
    connection.execute(
        """UPDATE extreme_turning_attempts AS a
           SET exit_eligible_ordinal=(SELECT o.universe_rank FROM extreme_state_observations o
               WHERE o.contract_version=a.contract_version AND o.run_id=a.exit_run_id
                 AND o.cg_id=a.cg_id AND o.horizon=a.horizon),
               exit_provider_market_cap_rank=(SELECT o.market_cap_rank FROM extreme_state_observations o
               WHERE o.contract_version=a.contract_version AND o.run_id=a.exit_run_id
                 AND o.cg_id=a.cg_id AND o.horizon=a.horizon)
           WHERE exit_eligible_ordinal IS NULL OR exit_provider_market_cap_rank IS NULL"""
    )
    connection.execute(
        """UPDATE extreme_candidate_risk_sets AS r
           SET eligible_ordinal=(SELECT o.universe_rank FROM extreme_state_observations o
               WHERE o.contract_version=r.contract_version AND o.run_id=r.anchor_run_id
                 AND o.cg_id=r.cg_id AND o.horizon=r.horizon),
               provider_market_cap_rank=(SELECT o.market_cap_rank FROM extreme_state_observations o
               WHERE o.contract_version=r.contract_version AND o.run_id=r.anchor_run_id
                 AND o.cg_id=r.cg_id AND o.horizon=r.horizon)
           WHERE eligible_ordinal IS NULL OR provider_market_cap_rank IS NULL"""
    )
    tie_key = json.dumps(
        ["horizon_return_desc_or_asc", "provider_market_cap_rank_asc", "coingecko_id_asc"],
        separators=(",", ":"),
    )
    connection.execute(
        """INSERT OR IGNORE INTO extreme_rank_lineage_contracts(
        contract_version,rank_lineage_version,provider_rank_definition,eligible_ordinal_definition,
        tie_key_json,created_at,status) VALUES(?,?,?,?,?,?,?)""",
        (
            ACTIVE_CONTRACT_VERSION,
            RANK_LINEAGE_VERSION,
            "CoinGecko market_cap_rank as received before Trend Reaper eligibility filters",
            "one-based position after provider top-300, price, and 24h-volume eligibility gates",
            tie_key,
            datetime.now(timezone.utc).isoformat(),
            "active",
        ),
    )
    rank_contract = connection.execute(
        "SELECT rank_lineage_version,tie_key_json,status FROM extreme_rank_lineage_contracts WHERE contract_version=?",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    if rank_contract is None or tuple(rank_contract) != (RANK_LINEAGE_VERSION, tie_key, "active"):
        raise RuntimeError("Extreme rank-lineage contract does not match the active implementation.")
    connection.execute(
        """INSERT OR IGNORE INTO extreme_inference_maturity_contracts(
        contract_version,maturity_version,market_time_block_hours,minimum_confirmed_episodes,
        minimum_relapsed_episodes,minimum_effective_clusters,created_at,status)
        VALUES(?,?,?,?,?,?,?,?)""",
        (
            ACTIVE_CONTRACT_VERSION,
            INFERENCE_MATURITY_VERSION,
            MATURITY_BLOCK_HOURS,
            MIN_CONFIRMED_EPISODES_PER_STRATUM,
            MIN_RELAPSED_EPISODES_PER_STRATUM,
            MIN_EFFECTIVE_CLUSTERS_PER_STRATUM,
            datetime.now(timezone.utc).isoformat(),
            "active",
        ),
    )
    maturity_contract = connection.execute(
        """SELECT maturity_version,market_time_block_hours,minimum_confirmed_episodes,
                  minimum_relapsed_episodes,minimum_effective_clusters,status
           FROM extreme_inference_maturity_contracts WHERE contract_version=?""",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    expected_maturity = (
        INFERENCE_MATURITY_VERSION,
        MATURITY_BLOCK_HOURS,
        MIN_CONFIRMED_EPISODES_PER_STRATUM,
        MIN_RELAPSED_EPISODES_PER_STRATUM,
        MIN_EFFECTIVE_CLUSTERS_PER_STRATUM,
        "active",
    )
    if maturity_contract is None or tuple(maturity_contract) != expected_maturity:
        raise RuntimeError("Extreme inference-maturity contract does not match the active implementation.")
    feature_columns_json = json.dumps(CANDIDATE_FEATURE_COLUMNS, separators=(",", ":"))
    population_policy = "retain every frozen case and control regardless of Binance or Hyperliquid availability"
    missing_value_policy = "missing source values remain null and venue coverage is explicit; missing is never zero"
    connection.execute(
        """INSERT OR IGNORE INTO extreme_candidate_feature_contracts(
        contract_version,feature_readiness_version,feature_columns_json,population_policy,
        missing_value_policy,created_at,status) VALUES(?,?,?,?,?,?,?)""",
        (
            ACTIVE_CONTRACT_VERSION,
            CANDIDATE_FEATURE_READINESS_VERSION,
            feature_columns_json,
            population_policy,
            missing_value_policy,
            datetime.now(timezone.utc).isoformat(),
            "active",
        ),
    )
    feature_contract = connection.execute(
        """SELECT feature_readiness_version,feature_columns_json,population_policy,
                  missing_value_policy,status FROM extreme_candidate_feature_contracts
           WHERE contract_version=?""",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    expected_feature_contract = (
        CANDIDATE_FEATURE_READINESS_VERSION,
        feature_columns_json,
        population_policy,
        missing_value_policy,
        "active",
    )
    if feature_contract is None or tuple(feature_contract) != expected_feature_contract:
        raise RuntimeError("Extreme candidate-feature contract does not match the active implementation.")
    candidate_view = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type='view' AND name='extreme_candidate_feature_ledger'"
    ).fetchone()
    if candidate_view is None or "has_hyperliquid" not in str(candidate_view[0]):
        connection.executescript(CANDIDATE_FEATURE_VIEW)
    lag_hours_json = json.dumps(PRE_EXIT_LAG_HOURS, separators=(",", ":"))
    connection.execute(
        """INSERT OR IGNORE INTO extreme_pre_exit_path_contracts(
        contract_version,path_version,lag_hours_json,match_tolerance_minutes,
        same_episode_required,origin_membership_required,outcome_columns_forbidden,created_at,status)
        VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            ACTIVE_CONTRACT_VERSION,
            PRE_EXIT_PATH_VERSION,
            lag_hours_json,
            PRE_EXIT_MATCH_TOLERANCE_MINUTES,
            1,
            1,
            1,
            datetime.now(timezone.utc).isoformat(),
            "active",
        ),
    )
    path_contract = connection.execute(
        """SELECT path_version,lag_hours_json,match_tolerance_minutes,same_episode_required,
                  origin_membership_required,outcome_columns_forbidden,status
           FROM extreme_pre_exit_path_contracts WHERE contract_version=?""",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    expected_path_contract = (
        PRE_EXIT_PATH_VERSION,
        lag_hours_json,
        PRE_EXIT_MATCH_TOLERANCE_MINUTES,
        1,
        1,
        1,
        "active",
    )
    if path_contract is None or tuple(path_contract) != expected_path_contract:
        raise RuntimeError("Extreme pre-exit path contract does not match the active implementation.")
    # One stable join surface prevents future feature work from silently
    # ignoring data already preserved by the collector.
    feature_view = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type='view' AND name='extreme_feature_ledger'"
    ).fetchone()
    if feature_view is None or "eligible_ordinal" not in str(feature_view[0]):
        connection.executescript(FEATURE_LEDGER_VIEW)
    connection.execute("PRAGMA optimize")


def _ensure_contract(connection: sqlite3.Connection, run_id: int) -> sqlite3.Row:
    connection.row_factory = sqlite3.Row
    ensure_extreme_research_schema(connection)
    row = connection.execute(
        "SELECT * FROM extreme_research_contracts WHERE contract_version=?",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    if row is None:
        connection.execute(
            """INSERT INTO extreme_research_contracts(
            contract_version,state_version,registry_version,source_calculation_version,
            universe_definition,extreme_size,minimum_24h_volume_usd,created_at,
            prospective_start_run_id,status) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                ACTIVE_CONTRACT_VERSION, STATE_VERSION, REGISTRY_VERSION, CALCULATION_VERSION,
                "point_in_time_coingecko_top_300_market_cap_with_50k_volume_floor",
                EXTREME_SIZE, MIN_24H_VOLUME_USD, datetime.now(timezone.utc).isoformat(), run_id, "active",
            ),
        )
        row = connection.execute(
            "SELECT * FROM extreme_research_contracts WHERE contract_version=?",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()
    expected = (STATE_VERSION, REGISTRY_VERSION, CALCULATION_VERSION, EXTREME_SIZE, MIN_24H_VOLUME_USD, "active")
    actual = (row["state_version"], row["registry_version"], row["source_calculation_version"], row["extreme_size"], row["minimum_24h_volume_usd"], row["status"])
    if actual != expected:
        raise RuntimeError("Extreme research contract does not match the active implementation.")
    return row


def _memberships(rows: list[sqlite3.Row], field: str) -> dict[str, tuple[str, int | None]]:
    valid = [row for row in rows if _finite(row[field]) is not None]
    winners = sorted(valid, key=lambda row: (-float(row[field]), _provider_market_cap_rank(row), row["cg_id"]))[:EXTREME_SIZE]
    losers = sorted(valid, key=lambda row: (float(row[field]), _provider_market_cap_rank(row), row["cg_id"]))[:EXTREME_SIZE]
    result = {row["cg_id"]: ("middle", None) for row in valid}
    for rank, row in enumerate(winners, 1):
        result[row["cg_id"]] = ("winner", rank)
    for rank, row in enumerate(losers, 1):
        # With at least 60 valid assets the tails cannot overlap. Fail closed if
        # a damaged source run violates that invariant.
        if result.get(row["cg_id"], (None,))[0] == "winner":
            raise RuntimeError("Winner and loser tails overlap; the source run is too small.")
        result[row["cg_id"]] = ("loser", rank)
    return result


def _open_episode(connection: sqlite3.Connection, cg_id: str, horizon: str) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM extreme_origin_episodes WHERE contract_version=? AND cg_id=? AND horizon=? AND status='open'",
        (ACTIVE_CONTRACT_VERSION, cg_id, horizon),
    ).fetchone()


def _pending_attempt(connection: sqlite3.Connection, episode_id: int) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM extreme_turning_attempts WHERE contract_version=? AND episode_id=? AND status='pending'",
        (ACTIVE_CONTRACT_VERSION, episode_id),
    ).fetchone()


def _open_origin(connection: sqlite3.Connection, observation: sqlite3.Row) -> int:
    cursor = connection.execute(
        """INSERT INTO extreme_origin_episodes(
        contract_version,evidence_class,cg_id,symbol,horizon,origin_side,start_run_id,start_at,
        start_change,start_side_rank,last_run_id,last_at,last_membership,last_change,last_side_rank,observed_snapshots,status)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            ACTIVE_CONTRACT_VERSION, "prospective", observation["cg_id"], observation["symbol"],
            observation["horizon"], observation["membership"], observation["run_id"], observation["captured_at"],
            observation["source_change"], observation["side_rank"], observation["run_id"], observation["captured_at"],
            observation["membership"], observation["source_change"], observation["side_rank"], 1, "open",
        ),
    )
    return int(cursor.lastrowid)


def _update_episode(connection: sqlite3.Connection, episode_id: int, observation: sqlite3.Row) -> None:
    connection.execute(
        """UPDATE extreme_origin_episodes SET last_run_id=?,last_at=?,last_membership=?,last_change=?,last_side_rank=?,
        observed_snapshots=observed_snapshots+1 WHERE id=?""",
        (observation["run_id"], observation["captured_at"], observation["membership"], observation["source_change"], observation["side_rank"], episode_id),
    )


def _start_attempt(connection: sqlite3.Connection, episode: sqlite3.Row, observation: sqlite3.Row, *, status: str) -> int:
    cursor = connection.execute(
        """INSERT INTO extreme_turning_attempts(
        contract_version,episode_id,evidence_class,cg_id,symbol,horizon,origin_side,exit_run_id,exit_at,
        exit_membership,exit_change,prior_side_rank,exit_universe_rank,exit_eligible_ordinal,
        exit_provider_market_cap_rank,status,outcome_run_id,outcome_at,outcome_membership,outcome_change,
        elapsed_minutes) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            ACTIVE_CONTRACT_VERSION, episode["id"], "prospective", episode["cg_id"], observation["symbol"],
            episode["horizon"], episode["origin_side"], observation["run_id"], observation["captured_at"],
            observation["membership"], observation["source_change"], episode["last_side_rank"] or episode["start_side_rank"],
            observation["universe_rank"], observation["universe_rank"], observation["market_cap_rank"], status,
            observation["run_id"] if status == "confirmed" else None,
            observation["captured_at"] if status == "confirmed" else None,
            observation["membership"] if status == "confirmed" else None,
            observation["source_change"] if status == "confirmed" else None,
            0.0 if status == "confirmed" else None,
        ),
    )
    attempt_id=int(cursor.lastrowid)
    _materialize_candidate_risk_set(connection,attempt_id)
    return attempt_id


def _finish_attempt(connection: sqlite3.Connection, attempt: sqlite3.Row, observation: sqlite3.Row, status: str) -> None:
    connection.execute(
        """UPDATE extreme_turning_attempts SET status=?,outcome_run_id=?,outcome_at=?,outcome_membership=?,
        outcome_change=?,elapsed_minutes=? WHERE id=?""",
        (status, observation["run_id"], observation["captured_at"], observation["membership"], observation["source_change"], _minutes(observation["captured_at"], attempt["exit_at"]), attempt["id"]),
    )


def _materialize_candidate_risk_set(connection: sqlite3.Connection, attempt_id: int) -> int:
    """Freeze the comparison population using only the last pre-exit run."""
    attempt = connection.execute(
        "SELECT * FROM extreme_turning_attempts WHERE contract_version=? AND id=?",
        (ACTIVE_CONTRACT_VERSION, attempt_id),
    ).fetchone()
    if attempt is None:
        raise RuntimeError(f"Turning attempt {attempt_id} does not exist.")
    existing = connection.execute(
        "SELECT COUNT(*) FROM extreme_candidate_risk_sets WHERE contract_version=? AND attempt_id=?",
        (ACTIVE_CONTRACT_VERSION, attempt_id),
    ).fetchone()[0]
    if existing:
        _materialize_candidate_feature_paths(connection, attempt_id)
        return int(existing)
    anchor = connection.execute(
        """SELECT run_id,captured_at FROM extreme_state_observations
           WHERE contract_version=? AND cg_id=? AND horizon=? AND membership=? AND run_id<?
           ORDER BY run_id DESC LIMIT 1""",
        (ACTIVE_CONTRACT_VERSION, attempt["cg_id"], attempt["horizon"], attempt["origin_side"], attempt["exit_run_id"]),
    ).fetchone()
    if anchor is None:
        raise RuntimeError(f"Turning attempt {attempt_id} has no observed pre-exit origin anchor.")
    members = connection.execute(
        """SELECT o.cg_id,o.symbol,o.source_change,o.side_rank,o.universe_rank,o.market_cap_rank,
                  e.id AS control_episode_id,COALESCE(a.source_payload_json,'{}') AS source_payload_json
           FROM extreme_state_observations o
           JOIN extreme_origin_episodes e
             ON e.contract_version=o.contract_version AND e.cg_id=o.cg_id AND e.horizon=o.horizon
            AND e.origin_side=? AND e.start_run_id<=o.run_id
            AND (e.end_run_id IS NULL OR e.end_run_id>=o.run_id)
            AND e.id=(SELECT MAX(e2.id) FROM extreme_origin_episodes e2
                      WHERE e2.contract_version=o.contract_version AND e2.cg_id=o.cg_id
                        AND e2.horizon=o.horizon AND e2.origin_side=? AND e2.start_run_id<=o.run_id
                        AND (e2.end_run_id IS NULL OR e2.end_run_id>=o.run_id))
           JOIN internals_assets a ON a.run_id=o.run_id AND a.cg_id=o.cg_id
           WHERE o.contract_version=? AND o.run_id=? AND o.horizon=? AND o.membership=?
           ORDER BY o.side_rank,o.universe_rank,o.cg_id""",
        (attempt["origin_side"], attempt["origin_side"], ACTIVE_CONTRACT_VERSION, anchor["run_id"], attempt["horizon"], attempt["origin_side"]),
    ).fetchall()
    cases = sum(row["cg_id"] == attempt["cg_id"] for row in members)
    if cases != 1:
        raise RuntimeError(f"Turning attempt {attempt_id} risk set has {cases} cases; exactly one is required.")
    connection.executemany(
        """INSERT INTO extreme_candidate_risk_sets(
        contract_version,attempt_id,candidate_exit_run_id,anchor_run_id,anchor_at,horizon,origin_side,
        control_episode_id,cg_id,symbol,source_change,side_rank,universe_rank,eligible_ordinal,
        provider_market_cap_rank,is_case,source_payload_json)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        [(
            ACTIVE_CONTRACT_VERSION, attempt_id, attempt["exit_run_id"], anchor["run_id"], anchor["captured_at"],
            attempt["horizon"], attempt["origin_side"], row["control_episode_id"], row["cg_id"], row["symbol"],
            row["source_change"], row["side_rank"], row["universe_rank"], row["universe_rank"],
            row["market_cap_rank"], int(row["cg_id"] == attempt["cg_id"]),
            row["source_payload_json"],
        ) for row in members],
    )
    _materialize_candidate_feature_paths(connection, attempt_id)
    return len(members)


def _log_ratio(after: Any, before: Any) -> float | None:
    after_value, before_value = _finite(after), _finite(before)
    if after_value is None or before_value is None or after_value <= 0 or before_value <= 0:
        return None
    return math.log(after_value / before_value)


def _percent_move(after: Any, before: Any) -> float | None:
    after_value, before_value = _finite(after), _finite(before)
    if after_value is None or before_value is None or before_value <= 0:
        return None
    return 100.0 * (after_value / before_value - 1.0)


def _materialize_candidate_feature_paths(connection: sqlite3.Connection, attempt_id: int) -> int:
    """Freeze fixed pre-exit paths without consulting the attempt outcome."""
    attempt = connection.execute(
        "SELECT id,contract_version,exit_run_id,exit_at FROM extreme_turning_attempts WHERE contract_version=? AND id=?",
        (ACTIVE_CONTRACT_VERSION, attempt_id),
    ).fetchone()
    if attempt is None:
        raise RuntimeError(f"Turning attempt {attempt_id} does not exist for path materialization.")
    members = connection.execute(
        """SELECT f.*,e.start_at AS episode_start_at
           FROM extreme_candidate_feature_ledger f
           JOIN extreme_origin_episodes e ON e.contract_version=f.contract_version
             AND e.id=f.control_episode_id
           WHERE f.contract_version=? AND f.attempt_id=? ORDER BY f.is_case DESC,f.cg_id""",
        (ACTIVE_CONTRACT_VERSION, attempt_id),
    ).fetchall()
    if not members:
        return 0
    expected = len(members) * len(PRE_EXIT_LAG_HOURS)
    existing = connection.execute(
        "SELECT COUNT(*) FROM extreme_pre_exit_paths WHERE contract_version=? AND attempt_id=?",
        (ACTIVE_CONTRACT_VERSION, attempt_id),
    ).fetchone()[0]
    if int(existing) == expected:
        return 0
    exit_at = _parse(attempt["exit_at"])
    rows: list[tuple[Any, ...]] = []
    tolerance = timedelta(minutes=PRE_EXIT_MATCH_TOLERANCE_MINUTES)
    for anchor in members:
        history = connection.execute(
            """SELECT o.run_id,o.captured_at,o.membership,o.source_change,o.side_rank,
                      o.market_cap_rank,a.price,a.cg_volume,a.binance_quote_volume,a.binance_trades,
                      a.hl_volume,a.hl_open_interest,a.hl_funding,a.hl_premium,
                      CASE WHEN a.binance_symbol IS NULL THEN 0 ELSE 1 END AS has_binance,
                      CASE WHEN a.hl_coin IS NULL THEN 0 ELSE 1 END AS has_hyperliquid
               FROM extreme_state_observations o
               JOIN internals_assets a ON a.run_id=o.run_id AND a.cg_id=o.cg_id
               WHERE o.contract_version=? AND o.cg_id=? AND o.horizon=? AND o.run_id<?
                 AND o.captured_at>=? ORDER BY o.captured_at""",
            (
                ACTIVE_CONTRACT_VERSION,
                anchor["cg_id"],
                anchor["horizon"],
                attempt["exit_run_id"],
                anchor["episode_start_at"],
            ),
        ).fetchall()
        for lag_hours in PRE_EXIT_LAG_HOURS:
            target = exit_at - timedelta(hours=lag_hours)
            target_at = target.isoformat()
            matched = None
            missing_reason = None
            if target < _parse(anchor["episode_start_at"]):
                missing_reason = "before_episode_start"
            else:
                near = [
                    row for row in history
                    if abs(_parse(row["captured_at"]) - target) <= tolerance
                ]
                origin_near = [row for row in near if row["membership"] == anchor["origin_side"]]
                if origin_near:
                    matched = min(origin_near, key=lambda row: abs((_parse(row["captured_at"]) - target).total_seconds()))
                elif near:
                    nearest = min(near, key=lambda row: abs((_parse(row["captured_at"]) - target).total_seconds()))
                    missing_reason = "missing_return_at_lag" if nearest["membership"] == "missing" else "not_origin_extreme_at_lag"
                else:
                    source_run = connection.execute(
                        """SELECT 1 FROM extreme_state_runs WHERE contract_version=?
                           AND captured_at BETWEEN ? AND ? LIMIT 1""",
                        (ACTIVE_CONTRACT_VERSION, (target-tolerance).isoformat(), (target+tolerance).isoformat()),
                    ).fetchone()
                    missing_reason = "asset_or_return_missing_at_lag" if source_run else "provider_gap_at_lag"
            availability = "matched" if matched is not None else "unavailable"
            matched_at = matched["captured_at"] if matched is not None else None
            actual_lag = _minutes(attempt["exit_at"], matched_at) if matched_at else None
            target_error = abs((_parse(matched_at) - target).total_seconds()) / 60.0 if matched_at else None
            lag_source_change = _finite(matched["source_change"]) if matched is not None else None
            source_delta = (
                float(anchor["source_change"]) - lag_source_change
                if lag_source_change is not None else None
            )
            lag_side_rank = int(matched["side_rank"]) if matched is not None and matched["side_rank"] is not None else None
            lag_provider_rank = int(matched["market_cap_rank"]) if matched is not None and matched["market_cap_rank"] is not None else None
            rows.append((
                ACTIVE_CONTRACT_VERSION,
                PRE_EXIT_PATH_VERSION,
                attempt_id,
                anchor["cg_id"],
                anchor["horizon"],
                anchor["origin_side"],
                anchor["is_case"],
                anchor["control_episode_id"],
                attempt["exit_run_id"],
                attempt["exit_at"],
                anchor["anchor_run_id"],
                anchor["anchor_at"],
                lag_hours,
                target_at,
                matched["run_id"] if matched is not None else None,
                matched_at,
                actual_lag,
                target_error,
                availability,
                missing_reason,
                anchor["source_change"],
                lag_source_change,
                source_delta,
                anchor["side_rank"],
                lag_side_rank,
                int(anchor["side_rank"]) - lag_side_rank if lag_side_rank is not None else None,
                anchor["provider_market_cap_rank"],
                lag_provider_rank,
                int(anchor["provider_market_cap_rank"]) - lag_provider_rank if lag_provider_rank is not None else None,
                _percent_move(anchor["price"], matched["price"]) if matched is not None else None,
                _log_ratio(anchor["cg_volume"], matched["cg_volume"]) if matched is not None else None,
                _log_ratio(anchor["binance_quote_volume"], matched["binance_quote_volume"]) if matched is not None else None,
                _log_ratio(anchor["binance_trades"], matched["binance_trades"]) if matched is not None else None,
                _log_ratio(anchor["hl_volume"], matched["hl_volume"]) if matched is not None else None,
                _log_ratio(anchor["hl_open_interest"], matched["hl_open_interest"]) if matched is not None else None,
                (float(anchor["hl_funding"]) - float(matched["hl_funding"])) if matched is not None and anchor["hl_funding"] is not None and matched["hl_funding"] is not None else None,
                (float(anchor["hl_premium"]) - float(matched["hl_premium"])) if matched is not None and anchor["hl_premium"] is not None and matched["hl_premium"] is not None else None,
                anchor["has_binance"],
                matched["has_binance"] if matched is not None else None,
                anchor["has_hyperliquid"],
                matched["has_hyperliquid"] if matched is not None else None,
            ))
    before = connection.total_changes
    connection.executemany(
        """INSERT OR IGNORE INTO extreme_pre_exit_paths VALUES(
        ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        rows,
    )
    return connection.total_changes - before


def _audit_membership_run(connection: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    source = connection.execute(
        "SELECT * FROM internals_assets WHERE run_id=? ORDER BY universe_rank,cg_id", (run_id,)
    ).fetchall()
    recorded = connection.execute(
        "SELECT * FROM extreme_state_observations WHERE contract_version=? AND run_id=?",
        (ACTIVE_CONTRACT_VERSION, run_id),
    ).fetchall()
    actual = {(row["cg_id"], row["horizon"]): row for row in recorded}
    membership_checks = membership_mismatches = count_mismatches = 0
    boundaries: dict[str, Any] = {}
    for horizon, field in HORIZONS.items():
        expected = _memberships(source, field)
        for row in source:
            membership_checks += 1
            wanted_membership, wanted_rank = expected.get(row["cg_id"], ("missing", None))
            seen = actual.get((row["cg_id"], horizon))
            if seen is None or seen["membership"] != wanted_membership or seen["side_rank"] != wanted_rank:
                membership_mismatches += 1
        for side, reverse in (("winner", True), ("loser", False)):
            ordered = sorted(
                (row for row in source if _finite(row[field]) is not None),
                key=lambda row: ((-float(row[field])) if reverse else float(row[field]), _provider_market_cap_rank(row), row["cg_id"]),
            )
            rows=[]
            for position in (29, 30, 31):
                if position > len(ordered):
                    continue
                row=ordered[position-1]
                seen=actual.get((row["cg_id"],horizon))
                rows.append({
                    "orderedPosition": position,
                    "cgId": row["cg_id"],
                    "symbol": row["symbol"],
                    "return": row[field],
                    "providerMarketCapRank": row["market_cap_rank"],
                    "eligibleOrdinal": row["universe_rank"],
                    "tieKey": [row[field], row["market_cap_rank"], row["cg_id"]],
                    "marketCapRank": row["market_cap_rank"],
                    "recordedMembership": seen["membership"] if seen else None,
                    "recordedSideRank": seen["side_rank"] if seen else None,
                })
            boundaries[f"{horizon}_{side}"]=rows
        winner_count=sum(row["membership"]=="winner" and row["horizon"]==horizon for row in recorded)
        loser_count=sum(row["membership"]=="loser" and row["horizon"]==horizon for row in recorded)
        count_mismatches += int(winner_count != EXTREME_SIZE) + int(loser_count != EXTREME_SIZE)
    status="passed" if membership_mismatches==0 and count_mismatches==0 else "failed"
    connection.execute(
        """INSERT OR REPLACE INTO extreme_ledger_run_audits VALUES(?,?,?,?,?,?,?,?,?)""",
        (ACTIVE_CONTRACT_VERSION,run_id,datetime.now(timezone.utc).isoformat(),len(source),membership_checks,membership_mismatches,count_mismatches,json.dumps(boundaries,separators=(",",":"),allow_nan=False),status),
    )
    return {"runId":run_id,"status":status,"membershipChecks":membership_checks,"membershipMismatches":membership_mismatches,"countMismatches":count_mismatches,"boundaries":boundaries}


def _censor_absent(connection: sqlite3.Connection, run_id: int, captured_at: str, observed: dict[tuple[str, str], str], gap: bool) -> int:
    censored = 0
    for episode in connection.execute(
        "SELECT * FROM extreme_origin_episodes WHERE contract_version=? AND status='open'",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchall():
        key=(episode["cg_id"], episode["horizon"])
        if observed.get(key) not in (None,"missing") and not gap:
            continue
        reason = "provider_gap" if gap else "missing_return" if key in observed else "universe_exit"
        attempt = _pending_attempt(connection, episode["id"])
        if attempt is not None:
            connection.execute(
                "UPDATE extreme_turning_attempts SET status='censored',outcome_run_id=?,outcome_at=?,outcome_membership=?,elapsed_minutes=? WHERE id=?",
                (run_id, captured_at, reason, _minutes(captured_at, attempt["exit_at"]), attempt["id"]),
            )
        connection.execute(
            "UPDATE extreme_origin_episodes SET status='censored',end_run_id=?,end_at=?,end_reason=? WHERE id=?",
            (run_id, captured_at, reason, episode["id"]),
        )
        censored += 1
    return censored


def record_extreme_research_run(connection: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    """Record ranked extreme membership and literal turning-point outcomes for one new source run."""
    connection.row_factory = sqlite3.Row
    _ensure_contract(connection, run_id)
    existing = connection.execute(
        "SELECT * FROM extreme_state_runs WHERE contract_version=? AND run_id=?",
        (ACTIVE_CONTRACT_VERSION, run_id),
    ).fetchone()
    if existing is not None:
        return {"status": "already_recorded", "runId": run_id, "observations": existing["observations"]}

    source = connection.execute(
        "SELECT * FROM internals_assets WHERE run_id=? ORDER BY universe_rank,cg_id", (run_id,)
    ).fetchall()
    if len(source) < 60:
        raise RuntimeError(f"Extreme research run {run_id} has only {len(source)} eligible assets; at least 60 are required.")
    captured_at = source[0]["captured_at"]
    previous = connection.execute(
        "SELECT run_id,captured_at FROM extreme_state_runs WHERE contract_version=? ORDER BY run_id DESC LIMIT 1",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    if previous is not None and int(previous["run_id"]) > run_id:
        raise RuntimeError("Extreme research runs must be recorded chronologically.")
    gap = previous is not None and _minutes(captured_at, previous["captured_at"]) > MAX_CONTINUITY_GAP_MINUTES

    observations: list[tuple[Any, ...]] = []
    counts: dict[str, int] = {"winner_24h": 0, "loser_24h": 0, "winner_7d": 0, "loser_7d": 0}
    for horizon, field in HORIZONS.items():
        memberships = _memberships(source, field)
        for row in source:
            change = _finite(row[field])
            membership, side_rank = memberships.get(row["cg_id"], ("missing", None))
            if membership in ("winner", "loser"):
                counts[f"{membership}_{horizon}"] += 1
            observations.append((
                ACTIVE_CONTRACT_VERSION, run_id, captured_at, "prospective", row["cg_id"], row["symbol"],
                horizon, membership, change, side_rank, row["universe_rank"], row["market_cap_rank"], row["cg_volume"],
            ))
    connection.executemany(
        "INSERT INTO extreme_state_observations VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", observations
    )

    opened = exits = confirmed = relapsed = 0
    current = connection.execute(
        "SELECT * FROM extreme_state_observations WHERE contract_version=? AND run_id=? ORDER BY universe_rank,horizon",
        (ACTIVE_CONTRACT_VERSION, run_id),
    ).fetchall()
    observation_states={(row["cg_id"],row["horizon"]):row["membership"] for row in current}
    censored = _censor_absent(connection, run_id, captured_at, observation_states, True) if gap else 0
    for observation in current:
        if observation["membership"] == "missing":
            continue
        episode = _open_episode(connection, observation["cg_id"], observation["horizon"])
        state = observation["membership"]
        if episode is None:
            if state in ("winner", "loser"):
                _open_origin(connection, observation)
                opened += 1
            continue
        origin = episode["origin_side"]
        opposite = "winner" if origin == "loser" else "loser"
        pending = _pending_attempt(connection, episode["id"])
        if state == origin:
            if pending is not None:
                _finish_attempt(connection, pending, observation, "relapsed")
                relapsed += 1
            _update_episode(connection, episode["id"], observation)
        elif state == "middle":
            if pending is None:
                _start_attempt(connection, episode, observation, status="pending")
                exits += 1
            _update_episode(connection, episode["id"], observation)
        elif state == opposite:
            if pending is None:
                _start_attempt(connection, episode, observation, status="confirmed")
                exits += 1
            else:
                _finish_attempt(connection, pending, observation, "confirmed")
            confirmed += 1
            _update_episode(connection, episode["id"], observation)
            connection.execute(
                "UPDATE extreme_origin_episodes SET status='confirmed',end_run_id=?,end_at=?,end_reason='opposite_extreme_entry' WHERE id=?",
                (run_id, captured_at, episode["id"]),
            )
            _open_origin(connection, observation)
            opened += 1
        else:
            raise RuntimeError(f"Unexpected extreme membership {state}.")
    if not gap:
        censored = _censor_absent(connection, run_id, captured_at, observation_states, False)

    connection.execute(
        """INSERT INTO extreme_state_runs(contract_version,run_id,captured_at,evidence_class,eligible_assets,
        observations,winner_24h,loser_24h,winner_7d,loser_7d) VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (ACTIVE_CONTRACT_VERSION, run_id, captured_at, "prospective", len(source), len(observations), counts["winner_24h"], counts["loser_24h"], counts["winner_7d"], counts["loser_7d"]),
    )
    audit=_audit_membership_run(connection,run_id)
    return {"status": "recorded", "runId": run_id, "eligibleAssets": len(source), "observations": len(observations), "counts": counts, "episodesOpened": opened, "turningPointExits": exits, "confirmedReversals": confirmed, "relapses": relapsed, "censored": censored,"ledgerAudit":audit}


def backfill_extreme_audit_infrastructure(path: str | Path) -> dict[str, int]:
    """One-time, outcome-blind migration of audits and candidate-time controls."""
    connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row
    try:
        ensure_extreme_research_schema(connection)
        ambiguous=connection.execute(
            "SELECT id,cg_id,horizon,end_run_id FROM extreme_origin_episodes WHERE contract_version=? AND status='censored' AND end_reason='universe_exit_or_missing'",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchall()
        for episode in ambiguous:
            observation=connection.execute(
                "SELECT membership FROM extreme_state_observations WHERE contract_version=? AND run_id=? AND cg_id=? AND horizon=?",
                (ACTIVE_CONTRACT_VERSION,episode["end_run_id"],episode["cg_id"],episode["horizon"]),
            ).fetchone()
            reason="missing_return" if observation is not None and observation["membership"]=="missing" else "universe_exit"
            connection.execute("UPDATE extreme_origin_episodes SET end_reason=? WHERE id=?",(reason,episode["id"]))
            connection.execute(
                "UPDATE extreme_turning_attempts SET outcome_membership=? WHERE contract_version=? AND episode_id=? AND status='censored' AND outcome_membership='universe_exit_or_missing'",
                (reason,ACTIVE_CONTRACT_VERSION,episode["id"]),
            )
        attempts=connection.execute(
            """SELECT id FROM extreme_turning_attempts a WHERE contract_version=?
               AND NOT EXISTS(SELECT 1 FROM extreme_candidate_risk_sets r
                              WHERE r.contract_version=a.contract_version AND r.attempt_id=a.id)
               ORDER BY exit_run_id,id""",(ACTIVE_CONTRACT_VERSION,),
        ).fetchall()
        risk_rows=0
        for row in attempts:
            risk_rows += _materialize_candidate_risk_set(connection,row["id"])
        runs=connection.execute(
            """SELECT run_id FROM extreme_state_runs s WHERE contract_version=?
               AND (NOT EXISTS(SELECT 1 FROM extreme_ledger_run_audits a
                               WHERE a.contract_version=s.contract_version AND a.run_id=s.run_id)
                    OR EXISTS(SELECT 1 FROM extreme_ledger_run_audits a
                              WHERE a.contract_version=s.contract_version AND a.run_id=s.run_id
                                AND instr(a.boundary_json,'providerMarketCapRank')=0))
               ORDER BY run_id""",(ACTIVE_CONTRACT_VERSION,),
        ).fetchall()
        for row in runs:
            _audit_membership_run(connection,row["run_id"])
        connection.commit()
        return {"attemptsMaterialized":len(attempts),"riskSetRows":risk_rows,"runsAudited":len(runs),"censorReasonsReconciled":len(ambiguous)}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def backfill_extreme_pre_exit_paths(path: str | Path) -> dict[str, int]:
    """Outcome-blind backfill of fixed pre-exit paths from immutable observations."""
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        ensure_extreme_research_schema(connection)
        attempts = connection.execute(
            """SELECT a.id FROM extreme_turning_attempts a
               WHERE a.contract_version=? AND
                 (SELECT COUNT(*) FROM extreme_pre_exit_paths p
                  WHERE p.contract_version=a.contract_version AND p.attempt_id=a.id)
                 < (SELECT COUNT(*) FROM extreme_candidate_risk_sets r
                    WHERE r.contract_version=a.contract_version AND r.attempt_id=a.id) * ?
               ORDER BY a.exit_run_id,a.id""",
            (ACTIVE_CONTRACT_VERSION, len(PRE_EXIT_LAG_HOURS)),
        ).fetchall()
        inserted = 0
        for row in attempts:
            inserted += _materialize_candidate_feature_paths(connection, int(row["id"]))
        connection.commit()
        return {"attemptsProcessed": len(attempts), "pathsInserted": inserted}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _ledger_audit_summary(connection: sqlite3.Connection) -> dict[str, Any]:
    audit=connection.execute(
        """SELECT COUNT(*),COALESCE(SUM(membership_checks),0),COALESCE(SUM(membership_mismatches),0),
                  COALESCE(SUM(count_mismatches),0),COALESCE(SUM(status='failed'),0)
           FROM extreme_ledger_run_audits WHERE contract_version=?""",(ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    expected_runs=connection.execute("SELECT COUNT(*) FROM extreme_state_runs WHERE contract_version=?",(ACTIVE_CONTRACT_VERSION,)).fetchone()[0]
    attempts=connection.execute("SELECT COUNT(*) FROM extreme_turning_attempts WHERE contract_version=?",(ACTIVE_CONTRACT_VERSION,)).fetchone()[0]
    covered_attempts=connection.execute("SELECT COUNT(DISTINCT attempt_id) FROM extreme_candidate_risk_sets WHERE contract_version=?",(ACTIVE_CONTRACT_VERSION,)).fetchone()[0]
    invalid_direct=connection.execute(
        """SELECT COUNT(*) FROM extreme_turning_attempts WHERE contract_version=?
           AND ((origin_side='loser' AND exit_membership='winner') OR (origin_side='winner' AND exit_membership='loser'))
           AND NOT(status='confirmed' AND outcome_run_id=exit_run_id AND ABS(COALESCE(elapsed_minutes,-1))<0.000001)""",(ACTIVE_CONTRACT_VERSION,),
    ).fetchone()[0]
    invalid_delayed=connection.execute(
        """SELECT COUNT(*) FROM extreme_turning_attempts WHERE contract_version=? AND exit_membership='middle'
           AND outcome_run_id=exit_run_id""",(ACTIVE_CONTRACT_VERSION,),
    ).fetchone()[0]
    invalid_case_sets=connection.execute(
        """SELECT COUNT(*) FROM (SELECT attempt_id,SUM(is_case) cases FROM extreme_candidate_risk_sets
           WHERE contract_version=? GROUP BY attempt_id HAVING cases!=1)""",(ACTIVE_CONTRACT_VERSION,),
    ).fetchone()[0]
    invalid_risk_rows=connection.execute(
        """SELECT COUNT(*) FROM extreme_candidate_risk_sets r
           LEFT JOIN extreme_state_observations o ON o.contract_version=r.contract_version
             AND o.run_id=r.anchor_run_id AND o.cg_id=r.cg_id AND o.horizon=r.horizon
           WHERE r.contract_version=? AND (r.anchor_run_id>=r.candidate_exit_run_id OR o.membership IS NULL OR o.membership!=r.origin_side)""",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()[0]
    observation_eligible_ordinal_mismatches=connection.execute(
        """SELECT COUNT(*) FROM extreme_state_observations o
           LEFT JOIN internals_assets a ON a.run_id=o.run_id AND a.cg_id=o.cg_id
           WHERE o.contract_version=? AND (a.cg_id IS NULL OR o.universe_rank IS NOT a.universe_rank)""",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()[0]
    observation_provider_rank_mismatches=connection.execute(
        """SELECT COUNT(*) FROM extreme_state_observations o
           LEFT JOIN internals_assets a ON a.run_id=o.run_id AND a.cg_id=o.cg_id
           WHERE o.contract_version=? AND (a.cg_id IS NULL OR o.market_cap_rank IS NOT a.market_cap_rank)""",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()[0]
    attempt_rank_lineage_mismatches=connection.execute(
        """SELECT COUNT(*) FROM extreme_turning_attempts a
           LEFT JOIN extreme_state_observations o ON o.contract_version=a.contract_version
             AND o.run_id=a.exit_run_id AND o.cg_id=a.cg_id AND o.horizon=a.horizon
           WHERE a.contract_version=? AND (o.cg_id IS NULL
             OR a.exit_eligible_ordinal IS NOT o.universe_rank
             OR a.exit_provider_market_cap_rank IS NOT o.market_cap_rank)""",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()[0]
    risk_set_rank_lineage_mismatches=connection.execute(
        """SELECT COUNT(*) FROM extreme_candidate_risk_sets r
           LEFT JOIN extreme_state_observations o ON o.contract_version=r.contract_version
             AND o.run_id=r.anchor_run_id AND o.cg_id=r.cg_id AND o.horizon=r.horizon
           WHERE r.contract_version=? AND (o.cg_id IS NULL
             OR r.eligible_ordinal IS NOT o.universe_rank
             OR r.provider_market_cap_rank IS NOT o.market_cap_rank)""",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()[0]
    duplicate_exits=connection.execute(
        """SELECT COUNT(*) FROM (SELECT episode_id,exit_run_id,COUNT(*) n FROM extreme_turning_attempts
           WHERE contract_version=? GROUP BY episode_id,exit_run_id HAVING n>1)""",(ACTIVE_CONTRACT_VERSION,),
    ).fetchone()[0]
    overlapping_attempts=connection.execute(
        """SELECT COUNT(*) FROM extreme_turning_attempts a JOIN extreme_turning_attempts b
             ON a.contract_version=b.contract_version AND a.episode_id=b.episode_id AND a.id<b.id
           WHERE a.contract_version=? AND a.exit_run_id<COALESCE(b.outcome_run_id,9223372036854775807)
             AND b.exit_run_id<COALESCE(a.outcome_run_id,9223372036854775807)""",(ACTIVE_CONTRACT_VERSION,),
    ).fetchone()[0]
    repeated_episode_attempts=connection.execute(
        "SELECT COUNT(*) FROM (SELECT episode_id FROM extreme_turning_attempts WHERE contract_version=? GROUP BY episode_id HAVING COUNT(*)>1)",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()[0]
    gap_transitions=connection.execute(
        """SELECT COUNT(*) FROM extreme_turning_attempts a JOIN extreme_state_runs r
             ON r.contract_version=a.contract_version AND r.run_id=a.exit_run_id
           WHERE a.contract_version=? AND
             (julianday(r.captured_at)-julianday((SELECT MAX(p.captured_at) FROM extreme_state_runs p
               WHERE p.contract_version=r.contract_version AND p.run_id<r.run_id)))*1440>?""",
        (ACTIVE_CONTRACT_VERSION,MAX_CONTINUITY_GAP_MINUTES),
    ).fetchone()[0]
    censor_reasons={row[0]:row[1] for row in connection.execute(
        "SELECT COALESCE(end_reason,'unknown'),COUNT(*) FROM extreme_origin_episodes WHERE contract_version=? AND status='censored' GROUP BY COALESCE(end_reason,'unknown')",
        (ACTIVE_CONTRACT_VERSION,),
    )}
    ambiguous_censors=censor_reasons.get("universe_exit_or_missing",0)
    latest=connection.execute(
        "SELECT run_id,boundary_json,status FROM extreme_ledger_run_audits WHERE contract_version=? ORDER BY run_id DESC LIMIT 1",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    violations={
        "unauditedRuns":expected_runs-audit[0],"membershipMismatches":audit[2],"listCountMismatches":audit[3],
        "failedRunAudits":audit[4],"attemptsWithoutFrozenRiskSet":attempts-covered_attempts,
        "invalidDirectJumpOutcomes":invalid_direct,"sameObservationMiddleConfirmations":invalid_delayed,
        "invalidRiskSets":invalid_case_sets,"invalidRiskRows":invalid_risk_rows,"transitionsAcrossProviderGaps":gap_transitions,
        "ambiguousCensorReasons":ambiguous_censors,"duplicateEpisodeExitAttempts":duplicate_exits,"overlappingAttemptWindows":overlapping_attempts,
        "observationEligibleOrdinalMismatches":observation_eligible_ordinal_mismatches,
        "observationProviderRankMismatches":observation_provider_rank_mismatches,
        "attemptRankLineageMismatches":attempt_rank_lineage_mismatches,
        "riskSetRankLineageMismatches":risk_set_rank_lineage_mismatches,
    }
    return {
        "status":"passed" if not any(violations.values()) else "failed","contractVersion":ACTIVE_CONTRACT_VERSION,
        "auditedRuns":audit[0],"expectedRuns":expected_runs,"membershipChecks":audit[1],"attempts":attempts,
        "riskSetsMaterialized":covered_attempts,"violations":violations,"censorReasons":censor_reasons,
        "repeatedAttemptEpisodes":repeated_episode_attempts,"dependencePolicy":"Repeated attempts may occur after relapse within one exposure episode; they are nested and never counted as independent episodes.",
        "directJumpPolicy":"An observed origin-tail to opposite-tail jump confirms immediately on the exit observation with zero observed elapsed minutes.",
        "latestBoundaryAudit":{"runId":latest["run_id"],"status":latest["status"],"rows":json.loads(latest["boundary_json"])} if latest else None,
    }


def _entity_count_summary(connection: sqlite3.Connection) -> dict[str, Any]:
    """Keep observations, episodes, attempts, and controls in separate denominators."""
    observations = connection.execute(
        "SELECT COUNT(*) FROM extreme_state_observations WHERE contract_version=?",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()[0]
    episode_statuses = {row[0]: row[1] for row in connection.execute(
        "SELECT status,COUNT(*) FROM extreme_origin_episodes WHERE contract_version=? GROUP BY status",
        (ACTIVE_CONTRACT_VERSION,),
    )}
    attempt_statuses = {row[0]: row[1] for row in connection.execute(
        "SELECT status,COUNT(*) FROM extreme_turning_attempts WHERE contract_version=? GROUP BY status",
        (ACTIVE_CONTRACT_VERSION,),
    )}
    episode_censors = {row[0]: row[1] for row in connection.execute(
        """SELECT COALESCE(end_reason,'unknown'),COUNT(*) FROM extreme_origin_episodes
           WHERE contract_version=? AND status='censored' GROUP BY COALESCE(end_reason,'unknown')""",
        (ACTIVE_CONTRACT_VERSION,),
    )}
    attempt_censors = {row[0]: row[1] for row in connection.execute(
        """SELECT COALESCE(outcome_membership,'unknown'),COUNT(*) FROM extreme_turning_attempts
           WHERE contract_version=? AND status='censored' GROUP BY COALESCE(outcome_membership,'unknown')""",
        (ACTIVE_CONTRACT_VERSION,),
    )}
    risk = connection.execute(
        """SELECT COUNT(*),COUNT(DISTINCT attempt_id)
           FROM extreme_candidate_risk_sets WHERE contract_version=?""",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    return {
        "observations": int(observations),
        "originEpisodes": {
            "total": int(sum(episode_statuses.values())),
            "byStatus": episode_statuses,
            "censorReasons": episode_censors,
        },
        "turningAttempts": {
            "total": int(sum(attempt_statuses.values())),
            "byStatus": attempt_statuses,
            "censorReasons": attempt_censors,
        },
        "frozenRiskSets": int(risk[1]),
        "riskSetRows": int(risk[0]),
        "denominatorPolicy": "Counts from observations, origin episodes, turning attempts, frozen risk sets, and risk-set rows are never combined into one rate. Censor reasons are reported separately for episodes and attempts.",
    }


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _majority_label(value: float | None) -> str:
    if value is None:
        return "unavailable"
    if abs(value - 0.5) < 1e-12:
        return "tied"
    return "confirmed_majority" if value > 0.5 else "relapsed_majority"


def _inference_maturity_summary(connection: sqlite3.Connection) -> dict[str, Any]:
    """Describe dependence and withhold inference until every frozen stratum is mature."""
    contract = connection.execute(
        "SELECT * FROM extreme_inference_maturity_contracts WHERE contract_version=?",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    rows = connection.execute(
        """SELECT id,episode_id,horizon,origin_side,status,exit_at
           FROM extreme_turning_attempts WHERE contract_version=? ORDER BY exit_at,id""",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchall()
    episode_rows = connection.execute(
        """SELECT id,horizon,origin_side,status FROM extreme_origin_episodes
           WHERE contract_version=?""",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchall()
    strata: list[dict[str, Any]] = []
    all_ready = True
    for horizon in HORIZONS:
        for origin_side in ("loser", "winner"):
            current = [row for row in rows if row["horizon"] == horizon and row["origin_side"] == origin_side]
            matured = [row for row in current if row["status"] in ("confirmed", "relapsed")]
            attempt_counts = {status: sum(row["status"] == status for row in current) for status in ("confirmed", "relapsed", "pending", "censored")}
            episodes = [row for row in episode_rows if row["horizon"] == horizon and row["origin_side"] == origin_side]
            episode_counts = {status: sum(row["status"] == status for row in episodes) for status in ("confirmed", "open", "censored")}
            confirmed_episode_ids = {int(row["episode_id"]) for row in matured if row["status"] == "confirmed"}
            relapsed_episode_ids = {int(row["episode_id"]) for row in matured if row["status"] == "relapsed"}
            mature_episode_ids = confirmed_episode_ids | relapsed_episode_ids
            per_episode: dict[int, list[int]] = {}
            per_block: dict[int, list[int]] = {}
            for row in matured:
                outcome = int(row["status"] == "confirmed")
                episode_id = int(row["episode_id"])
                block_id = int(_parse(row["exit_at"]).timestamp() // (MATURITY_BLOCK_HOURS * 3600))
                per_episode.setdefault(episode_id, []).append(outcome)
                per_block.setdefault(block_id, []).append(outcome)
            attempt_rate = _rate(attempt_counts["confirmed"], len(matured))
            episode_rate = (
                sum(sum(values) / len(values) for values in per_episode.values()) / len(per_episode)
                if per_episode else None
            )
            block_rate = (
                sum(sum(values) / len(values) for values in per_block.values()) / len(per_block)
                if per_block else None
            )
            labels = [_majority_label(value) for value in (attempt_rate, episode_rate, block_rate)]
            qualitative_agreement = "unavailable" not in labels and len(set(labels)) == 1
            effective_clusters = min(len(mature_episode_ids), len(per_block))
            blockers: list[str] = []
            if len(confirmed_episode_ids) < MIN_CONFIRMED_EPISODES_PER_STRATUM:
                blockers.append(f"needs {MIN_CONFIRMED_EPISODES_PER_STRATUM-len(confirmed_episode_ids)} more unique confirmed episode clusters")
            if len(relapsed_episode_ids) < MIN_RELAPSED_EPISODES_PER_STRATUM:
                blockers.append(f"needs {MIN_RELAPSED_EPISODES_PER_STRATUM-len(relapsed_episode_ids)} more unique relapsed episode clusters")
            if effective_clusters < MIN_EFFECTIVE_CLUSTERS_PER_STRATUM:
                blockers.append(f"needs {MIN_EFFECTIVE_CLUSTERS_PER_STRATUM-effective_clusters} more conservative independent clusters")
            if not qualitative_agreement:
                blockers.append("attempt-, episode-, and market-block-balanced majority labels disagree or are unavailable")
            ready = not blockers
            all_ready = all_ready and ready
            strata.append({
                "horizon": horizon,
                "originSide": origin_side,
                "status": "ready" if ready else "collecting",
                "attemptStates": attempt_counts,
                "episodeStates": episode_counts,
                "matureAttemptDenominator": len(matured),
                "uniqueMatureEpisodeClusters": len(mature_episode_ids),
                "uniqueConfirmedEpisodeClusters": len(confirmed_episode_ids),
                "uniqueRelapsedEpisodeClusters": len(relapsed_episode_ids),
                "marketTimeBlocks": len(per_block),
                "effectiveClusterCount": effective_clusters,
                "attemptWeightedConfirmationRate": attempt_rate,
                "episodeBalancedConfirmationRate": episode_rate,
                "marketBlockBalancedConfirmationRate": block_rate,
                "descriptiveMajorityLabels": {
                    "attemptWeighted": labels[0],
                    "episodeBalanced": labels[1],
                    "marketBlockBalanced": labels[2],
                },
                "qualitativeAgreement": qualitative_agreement,
                "blockers": blockers,
            })
    return {
        "status": "ready" if all_ready else "collecting",
        "inferenceEnabled": all_ready,
        "maturityVersion": contract["maturity_version"],
        "marketTimeBlockHours": contract["market_time_block_hours"],
        "minimumConfirmedEpisodesPerStratum": contract["minimum_confirmed_episodes"],
        "minimumRelapsedEpisodesPerStratum": contract["minimum_relapsed_episodes"],
        "minimumEffectiveClustersPerStratum": contract["minimum_effective_clusters"],
        "strata": strata,
        "ratePolicy": "Confirmation rates exclude pending and censored attempts from the matured denominator, while their counts remain explicit. The gate requires agreement across raw attempts, equal-weighted episode clusters, and equal-weighted six-hour market-time blocks.",
        "effectiveClusterPolicy": "The conservative effective cluster count is the smaller of unique matured exposure episodes and unique market-time blocks; it is a readiness bound, not a claim that either source of dependence is absent.",
    }


def _candidate_feature_readiness_summary(connection: sqlite3.Connection) -> dict[str, Any]:
    """Audit candidate-time feature availability without selecting or scoring a feature."""
    contract = connection.execute(
        "SELECT * FROM extreme_candidate_feature_contracts WHERE contract_version=?",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    risk_rows = connection.execute(
        "SELECT COUNT(*) FROM extreme_candidate_risk_sets WHERE contract_version=?",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()[0]
    view_counts = connection.execute(
        """SELECT COUNT(*),COALESCE(SUM(is_case),0),
                  COALESCE(SUM(CASE WHEN is_case=0 THEN 1 ELSE 0 END),0),
                  COALESCE(SUM(source_observation_at IS NULL),0)
           FROM extreme_candidate_feature_ledger WHERE contract_version=?""",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    view_columns = {row[1] for row in connection.execute("PRAGMA table_info(extreme_candidate_feature_ledger)")}
    forbidden = sorted(view_columns & {"status", "outcome_run_id", "outcome_at", "outcome_membership", "outcome_change", "elapsed_minutes"})
    field_rows: list[dict[str, Any]] = []
    maximum_gap = 0.0
    for field in CANDIDATE_FEATURE_COLUMNS:
        counts = connection.execute(
            f"""SELECT COUNT(*),COALESCE(SUM({field} IS NOT NULL),0),
                       COALESCE(SUM(is_case=1),0),COALESCE(SUM(is_case=1 AND {field} IS NOT NULL),0),
                       COALESCE(SUM(is_case=0),0),COALESCE(SUM(is_case=0 AND {field} IS NOT NULL),0)
                FROM extreme_candidate_feature_ledger WHERE contract_version=?""",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()
        case_rate = _rate(int(counts[3]), int(counts[2]))
        control_rate = _rate(int(counts[5]), int(counts[4]))
        gap = abs(case_rate - control_rate) if case_rate is not None and control_rate is not None else None
        maximum_gap = max(maximum_gap, gap or 0.0)
        source = "binance" if field.startswith("binance_") else "hyperliquid" if field.startswith("hl_") else "coingecko"
        field_rows.append({
            "field": field,
            "source": source,
            "available": int(counts[1]),
            "rows": int(counts[0]),
            "coveragePct": 100 * int(counts[1]) / int(counts[0]) if counts[0] else 0.0,
            "caseCoveragePct": 100 * case_rate if case_rate is not None else None,
            "controlCoveragePct": 100 * control_rate if control_rate is not None else None,
            "absoluteCaseControlGapPct": 100 * gap if gap is not None else None,
        })
    venue_rows: list[dict[str, Any]] = []
    for source, field in (("binance", "has_binance"), ("hyperliquid", "has_hyperliquid")):
        for horizon in HORIZONS:
            for origin_side in ("loser", "winner"):
                counts = connection.execute(
                    f"""SELECT COUNT(*),COALESCE(SUM(is_case),0),
                               COALESCE(SUM(is_case=1 AND {field}=1),0),
                               COALESCE(SUM(is_case=0),0),COALESCE(SUM(is_case=0 AND {field}=1),0),
                               COALESCE(SUM(provider_market_cap_rank<=50),0),
                               COALESCE(SUM(provider_market_cap_rank<=50 AND {field}=1),0),
                               COALESCE(SUM(provider_market_cap_rank>50),0),
                               COALESCE(SUM(provider_market_cap_rank>50 AND {field}=1),0)
                        FROM extreme_candidate_feature_ledger
                        WHERE contract_version=? AND horizon=? AND origin_side=?""",
                    (ACTIVE_CONTRACT_VERSION, horizon, origin_side),
                ).fetchone()
                venue_rows.append({
                    "source": source,
                    "horizon": horizon,
                    "originSide": origin_side,
                    "rows": int(counts[0]),
                    "caseCoveragePct": 100 * _rate(int(counts[2]), int(counts[1])) if counts[1] else None,
                    "controlCoveragePct": 100 * _rate(int(counts[4]), int(counts[3])) if counts[3] else None,
                    "top50CoveragePct": 100 * _rate(int(counts[6]), int(counts[5])) if counts[5] else None,
                    "rank51PlusCoveragePct": 100 * _rate(int(counts[8]), int(counts[7])) if counts[7] else None,
                })
    population_retained = int(view_counts[0]) == int(risk_rows)
    source_rows_complete = int(view_counts[3]) == 0
    leakage_safe = not forbidden
    status = "audited" if population_retained and source_rows_complete and leakage_safe else "failed"
    venue_case_control_gaps = [
        abs(float(row["caseCoveragePct"]) - float(row["controlCoveragePct"]))
        for row in venue_rows
        if row["caseCoveragePct"] is not None and row["controlCoveragePct"] is not None
    ]
    venue_size_gaps = [
        abs(float(row["top50CoveragePct"]) - float(row["rank51PlusCoveragePct"]))
        for row in venue_rows
        if row["top50CoveragePct"] is not None and row["rank51PlusCoveragePct"] is not None
    ]
    return {
        "status": status,
        "featureSelectionEnabled": False,
        "featureReadinessVersion": contract["feature_readiness_version"],
        "riskSetRows": int(risk_rows),
        "featureRows": int(view_counts[0]),
        "caseRows": int(view_counts[1]),
        "controlRows": int(view_counts[2]),
        "populationRetained": population_retained,
        "sourceRowsMissing": int(view_counts[3]),
        "leakageSafe": leakage_safe,
        "forbiddenOutcomeColumns": forbidden,
        "populationPolicy": contract["population_policy"],
        "missingValuePolicy": contract["missing_value_policy"],
        "maximumFieldCaseControlCoverageGapPct": 100 * maximum_gap,
        "maximumVenueCaseControlCoverageGapPct": max(venue_case_control_gaps, default=0.0),
        "maximumVenueSizeCoverageGapPct": max(venue_size_gaps, default=0.0),
        "fields": field_rows,
        "venueCoverageByStratum": venue_rows,
        "interpretation": "This is a pre-exit availability and selection-bias audit. It does not score features, compare outcomes, or claim a precursor pattern.",
    }


def _pre_exit_path_summary(connection: sqlite3.Connection) -> dict[str, Any]:
    contract = connection.execute(
        "SELECT * FROM extreme_pre_exit_path_contracts WHERE contract_version=?",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    risk_rows = connection.execute(
        "SELECT COUNT(*) FROM extreme_candidate_risk_sets WHERE contract_version=?",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()[0]
    expected = int(risk_rows) * len(PRE_EXIT_LAG_HOURS)
    counts = connection.execute(
        """SELECT COUNT(*),COALESCE(SUM(availability='matched'),0),
                  COALESCE(SUM(availability='unavailable'),0)
           FROM extreme_pre_exit_paths WHERE contract_version=?""",
        (ACTIVE_CONTRACT_VERSION,),
    ).fetchone()
    columns = {row[1] for row in connection.execute("PRAGMA table_info(extreme_pre_exit_paths)")}
    forbidden = sorted(columns & {"status", "outcome_run_id", "outcome_at", "outcome_membership", "outcome_change", "elapsed_minutes"})
    violations = {
        "pathCountMismatch": abs(expected - int(counts[0])),
        "wrongPathVersion": connection.execute(
            "SELECT COUNT(*) FROM extreme_pre_exit_paths WHERE contract_version=? AND path_version!=?",
            (ACTIVE_CONTRACT_VERSION, PRE_EXIT_PATH_VERSION),
        ).fetchone()[0],
        "matchedAtOrAfterExit": connection.execute(
            """SELECT COUNT(*) FROM extreme_pre_exit_paths WHERE contract_version=?
               AND availability='matched' AND (matched_run_id>=candidate_exit_run_id OR matched_at>=candidate_exit_at)""",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()[0],
        "outsideTolerance": connection.execute(
            """SELECT COUNT(*) FROM extreme_pre_exit_paths WHERE contract_version=?
               AND availability='matched' AND target_error_minutes>?""",
            (ACTIVE_CONTRACT_VERSION, PRE_EXIT_MATCH_TOLERANCE_MINUTES + 1e-9),
        ).fetchone()[0],
        "matchedWithoutReferences": connection.execute(
            """SELECT COUNT(*) FROM extreme_pre_exit_paths WHERE contract_version=?
               AND availability='matched' AND (matched_run_id IS NULL OR matched_at IS NULL OR missing_reason IS NOT NULL)""",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()[0],
        "unavailableWithoutReason": connection.execute(
            """SELECT COUNT(*) FROM extreme_pre_exit_paths WHERE contract_version=?
               AND availability='unavailable' AND missing_reason IS NULL""",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()[0],
        "wrongEpisodeOrMembership": connection.execute(
            """SELECT COUNT(*) FROM extreme_pre_exit_paths p
               LEFT JOIN extreme_origin_episodes e ON e.contract_version=p.contract_version
                 AND e.id=p.control_episode_id
               LEFT JOIN extreme_state_observations o ON o.contract_version=p.contract_version
                 AND o.run_id=p.matched_run_id AND o.cg_id=p.cg_id AND o.horizon=p.horizon
               WHERE p.contract_version=? AND p.availability='matched'
                 AND (e.id IS NULL OR p.matched_at<e.start_at OR o.membership IS NULL OR o.membership!=p.origin_side)""",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()[0],
        "forbiddenOutcomeColumns": len(forbidden),
    }
    by_lag = []
    for lag_hours in PRE_EXIT_LAG_HOURS:
        row = connection.execute(
            """SELECT COUNT(*),COALESCE(SUM(availability='matched'),0),
                      COALESCE(SUM(is_case=1),0),
                      COALESCE(SUM(is_case=1 AND availability='matched'),0),
                      COALESCE(SUM(is_case=0),0),
                      COALESCE(SUM(is_case=0 AND availability='matched'),0)
               FROM extreme_pre_exit_paths WHERE contract_version=? AND lag_hours=?""",
            (ACTIVE_CONTRACT_VERSION, lag_hours),
        ).fetchone()
        by_lag.append({
            "lagHours": lag_hours,
            "rows": int(row[0]),
            "matched": int(row[1]),
            "coveragePct": 100 * _rate(int(row[1]), int(row[0])) if row[0] else 0.0,
            "caseCoveragePct": 100 * _rate(int(row[3]), int(row[2])) if row[2] else None,
            "controlCoveragePct": 100 * _rate(int(row[5]), int(row[4])) if row[4] else None,
        })
    missing_reasons = {row[0]: row[1] for row in connection.execute(
        """SELECT COALESCE(missing_reason,'unknown'),COUNT(*) FROM extreme_pre_exit_paths
           WHERE contract_version=? AND availability='unavailable'
           GROUP BY COALESCE(missing_reason,'unknown') ORDER BY COUNT(*) DESC""",
        (ACTIVE_CONTRACT_VERSION,),
    )}
    status = "audited" if not any(violations.values()) else "failed"
    return {
        "status": status,
        "featureSelectionEnabled": False,
        "pathVersion": contract["path_version"],
        "lagHours": json.loads(contract["lag_hours_json"]),
        "matchToleranceMinutes": contract["match_tolerance_minutes"],
        "expectedPaths": expected,
        "pathRows": int(counts[0]),
        "matchedPaths": int(counts[1]),
        "unavailablePaths": int(counts[2]),
        "byLag": by_lag,
        "missingReasons": missing_reasons,
        "violations": violations,
        "forbiddenOutcomeColumns": forbidden,
        "interpretation": "Fixed paths describe measurements before candidate exit. They do not compare confirmed and relapsed outcomes or select a precursor.",
    }


def extreme_research_summary(path: str | Path, *, recent_limit: int = 12) -> dict[str, Any]:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        ensure_extreme_research_schema(connection)
        contract = connection.execute(
            "SELECT * FROM extreme_research_contracts WHERE contract_version=?", (ACTIVE_CONTRACT_VERSION,)
        ).fetchone()
        if contract is None:
            return {"status": "not_installed", "contractVersion": ACTIVE_CONTRACT_VERSION, "phase": 4}
        rank_contract = connection.execute(
            "SELECT * FROM extreme_rank_lineage_contracts WHERE contract_version=?",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()
        runs = connection.execute(
            "SELECT COUNT(*),MAX(run_id),MIN(captured_at),MAX(captured_at),COALESCE(SUM(observations),0) FROM extreme_state_runs WHERE contract_version=?",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()
        latest = connection.execute(
            "SELECT * FROM extreme_state_runs WHERE contract_version=? ORDER BY run_id DESC LIMIT 1",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()
        statuses = {row[0]: row[1] for row in connection.execute(
            "SELECT status,COUNT(*) FROM extreme_turning_attempts WHERE contract_version=? GROUP BY status",
            (ACTIVE_CONTRACT_VERSION,),
        )}
        by_channel: dict[str, dict[str, dict[str, int]]] = {}
        for row in connection.execute(
            "SELECT horizon,origin_side,status,COUNT(*) FROM extreme_turning_attempts WHERE contract_version=? GROUP BY horizon,origin_side,status",
            (ACTIVE_CONTRACT_VERSION,),
        ):
            by_channel.setdefault(row[0], {}).setdefault(row[1], {})[row[2]] = row[3]
        open_episodes = {row[0]: {side: count for side, count in connection.execute(
            "SELECT origin_side,COUNT(*) FROM extreme_origin_episodes WHERE contract_version=? AND status='open' AND horizon=? GROUP BY origin_side",
            (ACTIVE_CONTRACT_VERSION, row[0]),
        )} for row in connection.execute("SELECT DISTINCT horizon FROM extreme_state_observations WHERE contract_version=?", (ACTIVE_CONTRACT_VERSION,))}
        recent = [dict(row) for row in connection.execute(
            "SELECT * FROM extreme_turning_attempts WHERE contract_version=? ORDER BY exit_run_id DESC,id DESC LIMIT ?",
            (ACTIVE_CONTRACT_VERSION, recent_limit),
        )]
        ledger_audit=_ledger_audit_summary(connection)
        entity_counts=_entity_count_summary(connection)
        inference_maturity=_inference_maturity_summary(connection)
        candidate_feature_readiness=_candidate_feature_readiness_summary(connection)
        pre_exit_paths=_pre_exit_path_summary(connection)
        return {
            "status": "live" if runs[0] else "collecting", "phase": 4,
            "contractVersion": ACTIVE_CONTRACT_VERSION, "stateVersion": contract["state_version"],
            "registryVersion": contract["registry_version"], "universeDefinition": contract["universe_definition"],
            "rankLineageVersion": rank_contract["rank_lineage_version"],
            "rankDefinitions": {
                "providerMarketCapRank": rank_contract["provider_rank_definition"],
                "eligibleOrdinal": rank_contract["eligible_ordinal_definition"],
            },
            "tieBreakDefinition": json.loads(rank_contract["tie_key_json"]),
            "extremeSize": contract["extreme_size"], "minimum24hVolumeUsd": contract["minimum_24h_volume_usd"],
            "prospectiveStartRunId": contract["prospective_start_run_id"], "prospectiveStartAt": runs[2],
            "latestCapturedAt": runs[3], "runs": runs[0], "observations": runs[4],
            "latestCounts": dict(latest) if latest else {}, "attemptStatuses": statuses,
            "attemptsByChannel": by_channel, "openEpisodes": open_episodes, "recentAttempts": recent,
            "entityCounts": entity_counts,
            "inferenceMaturity": inference_maturity,
            "candidateFeatureReadiness": candidate_feature_readiness,
            "preExitPaths": pre_exit_paths,
            "turningPointDefinition": "first observed exit for an eligible attempt from the origin top/bottom-30 extreme into the middle or opposite tail; relapse permits a later dependent attempt",
            "confirmationDefinition": "entry into the opposite top/bottom-30 extreme for the same horizon; a direct tail-to-tail jump confirms immediately on its exit observation",
            "relapseDefinition": "re-entry into the origin extreme before opposite-tail confirmation",
            "ledgerAudit":ledger_audit,
            "researchBoundary": "The earlier sign-crossing study is archived and excluded. No historical top-300 membership is inferred from top-200 rows.",
        }
    finally:
        connection.close()

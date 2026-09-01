from __future__ import annotations

import json
import math
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import product
from pathlib import Path
from statistics import mean, stdev
from typing import Any, Callable, Iterable

from .metric_integrity import load_metric_integrity_summary
from .research_archive import ACTIVE_CONTRACT_VERSION
from .transition_features import FEATURE_CONTRACT_VERSION, MECHANICAL_BENCHMARK_LAG_MINUTES


DISCOVERY_VERSION = "transition-discovery-v2"
ANALYSIS_LAGS_MINUTES = (60, 360, 1440, 4320)
BLOCK_HOURS = 6
FOLD_FRACTIONS = (0.60, 0.20, 0.20)
FDR_THRESHOLD = 0.10
MIN_DISCOVERY_EVENTS = 30
MIN_DISCOVERY_BLOCKS = 6
MIN_SELECTION_EVENTS = 10
MIN_SELECTION_BLOCKS = 3
MIN_DISCOVERY_EFFECT = 0.04
MIN_SELECTION_EFFECT = 0.02
MIN_EVENT_COVERAGE = 0.60
MAX_CASE_ASSET_SHARE = 0.15
MIN_RISK_SET_MEMBERS = 10


SCHEMA = """
CREATE TABLE IF NOT EXISTS transition_discovery_contracts(
 contract_version TEXT PRIMARY KEY,
 discovery_version TEXT NOT NULL,
 feature_contract_version TEXT NOT NULL,
 built_at TEXT NOT NULL,
 source_latest_run_id INTEGER NOT NULL,
 method_json TEXT NOT NULL,
 feature_specs_json TEXT NOT NULL,
 metric_integrity_status TEXT NOT NULL,
 status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS transition_discovery_candidates(
 contract_version TEXT NOT NULL,
 discovery_version TEXT NOT NULL,
 candidate_id TEXT NOT NULL,
 horizon TEXT NOT NULL CHECK(horizon IN ('24h','7d')),
 direction TEXT NOT NULL CHECK(direction IN ('loser_to_winner','winner_to_loser')),
 lag_minutes INTEGER NOT NULL,
 feature_name TEXT NOT NULL,
 feature_family TEXT NOT NULL,
 research_role TEXT NOT NULL,
 promotable INTEGER NOT NULL,
 discovery_events INTEGER NOT NULL,
 discovery_blocks INTEGER NOT NULL,
 discovery_score REAL,
 discovery_ci_low REAL,
 discovery_ci_high REAL,
 discovery_p REAL,
 discovery_q REAL,
 selection_events INTEGER NOT NULL,
 selection_blocks INTEGER NOT NULL,
 selection_score REAL,
 holdout_events INTEGER NOT NULL,
 event_coverage REAL NOT NULL,
 largest_case_asset_share REAL,
 effect_direction TEXT,
 status TEXT NOT NULL,
 reason TEXT NOT NULL,
 PRIMARY KEY(contract_version,candidate_id)
);
CREATE INDEX IF NOT EXISTS idx_transition_discovery_status
 ON transition_discovery_candidates(contract_version,status,discovery_q);
CREATE TABLE IF NOT EXISTS transition_discovery_event_scores(
 contract_version TEXT NOT NULL,
 discovery_version TEXT NOT NULL,
 candidate_id TEXT NOT NULL,
 event_id INTEGER NOT NULL,
 fold TEXT NOT NULL CHECK(fold IN ('discovery','selection')),
 block_at TEXT NOT NULL,
 case_cg_id TEXT NOT NULL,
 risk_set_members INTEGER NOT NULL,
 case_percentile REAL NOT NULL,
 centered_score REAL NOT NULL,
 PRIMARY KEY(contract_version,candidate_id,event_id)
);
CREATE INDEX IF NOT EXISTS idx_transition_discovery_scores
 ON transition_discovery_event_scores(contract_version,candidate_id,fold,block_at);
CREATE TABLE IF NOT EXISTS transition_discovery_archives(
 contract_version TEXT NOT NULL,
 discovery_version TEXT NOT NULL,
 archived_at TEXT NOT NULL,
 contract_json TEXT NOT NULL,
 candidates_json TEXT NOT NULL,
 event_score_count INTEGER NOT NULL,
 reason TEXT NOT NULL,
 PRIMARY KEY(contract_version,discovery_version)
);
"""


@dataclass(frozen=True)
class FeatureSpec:
    name: str
    family: str
    role: str
    value: Callable[[sqlite3.Row, float], float | None]
    requires_integrity: bool = False
    promotable: bool = True


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _oriented(row: sqlite3.Row, value: Any, sign: float) -> float | None:
    number = _finite(value)
    return sign * number if number is not None else None


def _negative(row: sqlite3.Row, value: Any, sign: float) -> float | None:
    number = _finite(value)
    return -number if number is not None else None


def _log_positive(row: sqlite3.Row, value: Any, sign: float) -> float | None:
    number = _finite(value)
    return math.log1p(number) if number is not None and number >= 0 else None


def _turnover(row: sqlite3.Row, numerator: Any, sign: float) -> float | None:
    top, cap = _finite(numerator), _finite(row["market_cap"])
    return math.log1p(top / cap) if top is not None and top >= 0 and cap is not None and cap > 0 else None


FEATURE_SPECS = (
    FeatureSpec("distance_to_zero", "boundary", "mechanical_benchmark", lambda r, s: _negative(r, r["distance_to_zero"], s), promotable=False),
    FeatureSpec("oriented_change_1h", "momentum", "candidate_precursor", lambda r, s: _oriented(r, r["change_1h"], s)),
    FeatureSpec("oriented_rolling_delta", "momentum", "candidate_precursor", lambda r, s: _oriented(r, r["rolling_return_delta_pp"], s)),
    FeatureSpec("episode_exposure", "duration", "candidate_precursor", lambda r, s: _log_positive(r, r["episode_observed_exposure_minutes"], s)),
    FeatureSpec("universe_rank", "size", "candidate_precursor", lambda r, s: _negative(r, r["universe_rank"], s)),
    FeatureSpec("market_cap", "size", "candidate_precursor", lambda r, s: _log_positive(r, r["market_cap"], s)),
    FeatureSpec("coingecko_turnover", "participation", "candidate_precursor", lambda r, s: _turnover(r, r["cg_volume"], s), requires_integrity=True),
    FeatureSpec("binance_turnover", "participation", "candidate_precursor", lambda r, s: _turnover(r, r["binance_quote_volume"], s), requires_integrity=True),
    FeatureSpec("binance_trades", "participation", "candidate_precursor", lambda r, s: _log_positive(r, r["binance_trades"], s), requires_integrity=True),
    FeatureSpec("hyperliquid_volume", "derivatives", "candidate_precursor", lambda r, s: _log_positive(r, r["hl_volume"], s), requires_integrity=True),
    FeatureSpec("hyperliquid_open_interest", "derivatives", "candidate_precursor", lambda r, s: _log_positive(r, r["hl_open_interest"], s), requires_integrity=True),
    FeatureSpec("oriented_funding", "derivatives", "candidate_precursor", lambda r, s: _oriented(r, r["hl_funding"], s), requires_integrity=True),
    FeatureSpec("oriented_premium", "derivatives", "candidate_precursor", lambda r, s: _oriented(r, r["hl_premium"], s), requires_integrity=True),
    FeatureSpec("oriented_entering_move", "window_decomposition", "candidate_precursor", lambda r, s: _oriented(r, r["entering_log_move_pct"], s)),
    FeatureSpec("oriented_expiring_move", "window_decomposition", "mechanical_window_control", lambda r, s: _oriented(r, r["expiring_log_move_pct"], s)),
    FeatureSpec("oriented_reconstructed_delta", "window_decomposition", "candidate_precursor", lambda r, s: _oriented(r, r["reconstructed_log_delta_pct"], s)),
)


def _ensure_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA)
    connection.execute("PRAGMA optimize")


def _block_at(value: str) -> str:
    point = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if point.tzinfo is None:
        point = point.replace(tzinfo=timezone.utc)
    point = point.astimezone(timezone.utc)
    return point.replace(hour=(point.hour // BLOCK_HOURS) * BLOCK_HOURS, minute=0, second=0, microsecond=0).isoformat()


def _split_blocks(event_rows: Iterable[sqlite3.Row]) -> tuple[dict[int, str], dict[str, int]]:
    events = [(int(row["event_id"]), _block_at(row["event_at"])) for row in event_rows]
    blocks = sorted({block for _, block in events})
    if not blocks:
        return {}, {"discovery": 0, "selection": 0, "holdout": 0}
    discovery_end = max(1, int(len(blocks) * FOLD_FRACTIONS[0]))
    selection_end = max(discovery_end + 1, int(len(blocks) * (FOLD_FRACTIONS[0] + FOLD_FRACTIONS[1]))) if len(blocks) >= 3 else len(blocks)
    selection_end = min(selection_end, max(discovery_end, len(blocks) - 1)) if len(blocks) >= 2 else len(blocks)
    block_fold = {
        block: "discovery" if index < discovery_end else "selection" if index < selection_end else "holdout"
        for index, block in enumerate(blocks)
    }
    event_fold = {event_id: block_fold[block] for event_id, block in events}
    counts = Counter(event_fold.values())
    return event_fold, {name: counts.get(name, 0) for name in ("discovery", "selection", "holdout")}


def _prospective_learning_fold(event_at: str, prospective_start_at: str) -> str:
    """Assign each 6h live block once, without inspecting any feature value."""
    event_block = datetime.fromisoformat(_block_at(event_at))
    start_block = datetime.fromisoformat(_block_at(prospective_start_at))
    block_index = max(0, int((event_block - start_block).total_seconds() // (BLOCK_HOURS * 3600)))
    return "discovery" if block_index % 3 in (0, 1) else "selection"


def _eligible_before_freeze(event_at: str, frozen_at: str | None) -> bool:
    if frozen_at is None:
        return True
    event_time = datetime.fromisoformat(str(event_at).replace("Z", "+00:00"))
    freeze_time = datetime.fromisoformat(str(frozen_at).replace("Z", "+00:00"))
    return event_time <= freeze_time


def _case_percentile(values: list[float], case_index: int) -> float | None:
    if len(values) < MIN_RISK_SET_MEMBERS or not 0 <= case_index < len(values):
        return None
    case = values[case_index]
    less = sum(value < case for value in values)
    equal = sum(value == case for value in values)
    return (less + (equal - 1) / 2) / (len(values) - 1)


def _cluster_summary(scores: list[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[str, list[float]] = defaultdict(list)
    for score in scores:
        grouped[score["blockAt"]].append(score["score"])
    block_means = [mean(values) for values in grouped.values()]
    if not block_means:
        return {"events": 0, "blocks": 0, "score": None, "ciLow": None, "ciHigh": None, "p": None}
    estimate = mean(block_means)
    if len(block_means) < 2:
        return {"events": len(scores), "blocks": len(block_means), "score": estimate, "ciLow": None, "ciHigh": None, "p": None}
    standard_error = stdev(block_means) / math.sqrt(len(block_means))
    if standard_error == 0:
        p_value = 1.0 if estimate == 0 else (2 / (2 ** len(block_means)) if len(block_means) >= MIN_DISCOVERY_BLOCKS else None)
        low = high = estimate
    else:
        if len(block_means) < MIN_DISCOVERY_BLOCKS:
            p_value = None
        elif len(block_means) <= 20:
            observed = abs(estimate)
            extreme = sum(
                abs(sum(sign * value for sign, value in zip(signs, block_means)) / len(block_means)) >= observed - 1e-15
                for signs in product((-1.0, 1.0), repeat=len(block_means))
            )
            p_value = extreme / (2 ** len(block_means))
        else:
            z = abs(estimate / standard_error)
            p_value = math.erfc(z / math.sqrt(2))
        low, high = estimate - 1.96 * standard_error, estimate + 1.96 * standard_error
    return {"events": len(scores), "blocks": len(block_means), "score": estimate, "ciLow": low, "ciHigh": high, "p": p_value}


def _benjamini_hochberg(items: list[dict[str, Any]]) -> None:
    valid = sorted((item for item in items if item.get("discoveryP") is not None), key=lambda item: item["discoveryP"])
    running = 1.0
    for index in range(len(valid), 0, -1):
        item = valid[index - 1]
        running = min(running, float(item["discoveryP"]) * len(valid) / index)
        item["discoveryQ"] = min(1.0, running)


def _candidate_status(candidate: dict[str, Any], integrity_passed: bool) -> tuple[str, str]:
    if candidate["researchRole"] == "mechanical_benchmark":
        return "benchmark", "Retained as the distance-to-boundary benchmark; it cannot become a precursor candidate."
    if candidate["requiresIntegrity"] and not integrity_passed:
        return "quarantined", "The source-volume integrity gate has not passed, so this result cannot be promoted."
    if candidate["discoveryEvents"] < MIN_DISCOVERY_EVENTS or candidate["discoveryBlocks"] < MIN_DISCOVERY_BLOCKS:
        return "underpowered", "The discovery fold has too few events or independent six-hour blocks."
    if candidate["selectionEvents"] < MIN_SELECTION_EVENTS or candidate["selectionBlocks"] < MIN_SELECTION_BLOCKS:
        return "underpowered", "The chronological selection fold has too few events or independent six-hour blocks."
    if candidate["eventCoverage"] < MIN_EVENT_COVERAGE:
        return "insufficient_coverage", "Too many eligible events lack this feature."
    if candidate["discoveryQ"] is None or candidate["discoveryQ"] > FDR_THRESHOLD or abs(candidate["discoveryScore"] or 0) < MIN_DISCOVERY_EFFECT:
        return "failed_discovery", "The discovery effect did not clear the predeclared effect and false-discovery thresholds."
    discovery_sign = 1 if candidate["discoveryScore"] > 0 else -1
    selection = candidate["selectionScore"]
    if selection is None or discovery_sign * selection < MIN_SELECTION_EFFECT:
        return "failed_selection", "The effect did not retain its direction and minimum size in the later selection fold."
    if candidate["largestCaseAssetShare"] is not None and candidate["largestCaseAssetShare"] > MAX_CASE_ASSET_SHARE:
        return "concentration_risk", "More than 15% of usable cases came from one asset."
    return "provisional", "Passed bounded discovery and chronological selection; final holdout and prospective validation remain untouched."


def _feature_members(
    connection: sqlite3.Connection,
    horizon: str,
    direction: str,
    lag: int,
    folds: dict[int, str],
    *,
    included_folds: tuple[str, ...] = ("discovery", "selection"),
    evidence_class: str = "historical_reconstruction",
) -> Iterable[sqlite3.Row]:
    connection.execute("DROP TABLE IF EXISTS temp.phase6_events")
    connection.execute("CREATE TEMP TABLE phase6_events(event_id INTEGER PRIMARY KEY,fold TEXT NOT NULL)")
    connection.executemany(
        "INSERT INTO phase6_events(event_id,fold) VALUES(?,?)",
        [(event_id, fold) for event_id, fold in folds.items() if fold in included_folds],
    )
    return connection.execute(
        """SELECT p.event_id,a.fold,e.event_at,e.cg_id AS case_cg_id,e.episode_id AS case_episode_id,
        f.cg_id,f.open_episode_id,f.distance_to_zero,f.universe_rank,f.market_cap,f.change_1h,f.rolling_return_delta_pp,
        f.episode_observed_exposure_minutes,f.cg_volume,f.binance_quote_volume,f.binance_trades,
        f.hl_volume,f.hl_open_interest,f.hl_funding,f.hl_premium,f.entering_log_move_pct,
        f.expiring_log_move_pct,f.reconstructed_log_delta_pct
        FROM transition_event_feature_paths p
        JOIN phase6_events a ON a.event_id=p.event_id
        JOIN token_transition_events e ON e.contract_version=p.contract_version AND e.id=p.event_id
        JOIN transition_feature_observations f ON f.contract_version=p.contract_version
          AND f.run_id=p.feature_run_id AND f.horizon=e.horizon
          AND f.evidence_class=e.evidence_class AND f.episode_direction=e.direction
          AND f.open_episode_id IS NOT NULL
        WHERE p.contract_version=? AND p.evidence_class=?
          AND p.horizon=? AND p.direction=? AND p.lag_minutes=?
          AND p.path_status='available' AND p.candidate_eligible=1
        ORDER BY p.event_id,f.cg_id""",
        (ACTIVE_CONTRACT_VERSION, evidence_class, horizon, direction, lag),
    )


def _analyze_stratum(
    connection: sqlite3.Connection,
    horizon: str,
    direction: str,
    lag: int,
    prospective_start_at: str,
    frozen_at_by_candidate: dict[str, str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    historical_rows = connection.execute(
        """SELECT p.event_id,e.event_at FROM transition_event_feature_paths p
        JOIN token_transition_events e ON e.contract_version=p.contract_version AND e.id=p.event_id
        WHERE p.contract_version=? AND p.evidence_class='historical_reconstruction'
          AND p.horizon=? AND p.direction=? AND p.lag_minutes=?
          AND p.path_status='available' AND p.candidate_eligible=1 ORDER BY e.event_at,p.event_id""",
        (ACTIVE_CONTRACT_VERSION, horizon, direction, lag),
    ).fetchall()
    historical_folds, fold_counts = _split_blocks(historical_rows)
    prospective_rows = connection.execute(
        """SELECT p.event_id,e.event_at FROM transition_event_feature_paths p
        JOIN token_transition_events e ON e.contract_version=p.contract_version AND e.id=p.event_id
        WHERE p.contract_version=? AND p.evidence_class='prospective'
          AND p.horizon=? AND p.direction=? AND p.lag_minutes=?
          AND p.path_status='available' AND p.candidate_eligible=1 ORDER BY e.event_at,p.event_id""",
        (ACTIVE_CONTRACT_VERSION, horizon, direction, lag),
    ).fetchall()
    prospective_folds = {
        int(row["event_id"]): _prospective_learning_fold(row["event_at"], prospective_start_at)
        for row in prospective_rows
    }
    score_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    case_assets: dict[str, Counter[str]] = defaultdict(Counter)

    def process(folds: dict[int, str], evidence_class: str) -> None:
        current_event = None
        members: list[sqlite3.Row] = []

        def finish_event() -> None:
            if not members:
                return
            case_indexes = [index for index, member in enumerate(members) if member["cg_id"] == member["case_cg_id"] and member["open_episode_id"] == member["case_episode_id"]]
            if len(case_indexes) != 1:
                raise RuntimeError(f"Phase 6 event {members[0]['event_id']} does not contain exactly one lag-aligned case.")
            sign = 1.0 if direction == "loser_to_winner" else -1.0
            fold = members[0]["fold"]
            block = _block_at(members[0]["event_at"])
            for spec in FEATURE_SPECS:
                candidate_id = f"{horizon}:{direction}:{lag}:{spec.name}"
                frozen_at = frozen_at_by_candidate.get(candidate_id)
                if evidence_class == "prospective" and not _eligible_before_freeze(members[0]["event_at"], frozen_at):
                    continue
                values: list[float] = []
                case_index = None
                for index, member in enumerate(members):
                    value = spec.value(member, sign)
                    if value is None:
                        continue
                    if index == case_indexes[0]:
                        case_index = len(values)
                    values.append(value)
                if case_index is None:
                    continue
                percentile = _case_percentile(values, case_index)
                if percentile is None:
                    continue
                item = {"eventId": int(members[0]["event_id"]), "fold": fold, "blockAt": block,
                        "caseCgId": members[0]["case_cg_id"], "riskSetMembers": len(values),
                        "casePercentile": percentile, "score": percentile - 0.5}
                score_map[spec.name].append(item)
                case_assets[spec.name][members[0]["case_cg_id"]] += 1

        for member in _feature_members(
            connection, horizon, direction, lag, folds,
            included_folds=("discovery", "selection"), evidence_class=evidence_class,
        ):
            event_id = int(member["event_id"])
            if current_event is not None and event_id != current_event:
                finish_event()
                members = []
            current_event = event_id
            members.append(member)
        finish_event()

    process(historical_folds, "historical_reconstruction")
    process(prospective_folds, "prospective")

    candidates: list[dict[str, Any]] = []
    score_rows: list[dict[str, Any]] = []
    for spec in FEATURE_SPECS:
        scores = score_map.get(spec.name, [])
        discovery = [item for item in scores if item["fold"] == "discovery"]
        selection = [item for item in scores if item["fold"] == "selection"]
        disc_stats, select_stats = _cluster_summary(discovery), _cluster_summary(selection)
        usable = len(discovery) + len(selection)
        asset_counts = case_assets.get(spec.name, Counter())
        candidate_id = f"{horizon}:{direction}:{lag}:{spec.name}"
        frozen_at = frozen_at_by_candidate.get(candidate_id)
        eligible_prospective = sum(
            1 for row in prospective_rows if _eligible_before_freeze(row["event_at"], frozen_at)
        )
        total_analyzed = fold_counts["discovery"] + fold_counts["selection"] + eligible_prospective
        candidate = {
            "candidateId": candidate_id, "horizon": horizon, "direction": direction,
            "lagMinutes": lag, "featureName": spec.name, "featureFamily": spec.family,
            "researchRole": spec.role, "promotable": spec.promotable,
            "requiresIntegrity": spec.requires_integrity,
            "discoveryEvents": disc_stats["events"], "discoveryBlocks": disc_stats["blocks"],
            "discoveryScore": disc_stats["score"], "discoveryCiLow": disc_stats["ciLow"],
            "discoveryCiHigh": disc_stats["ciHigh"], "discoveryP": disc_stats["p"], "discoveryQ": None,
            "selectionEvents": select_stats["events"], "selectionBlocks": select_stats["blocks"],
            "selectionScore": select_stats["score"], "holdoutEvents": fold_counts["holdout"],
            "eventCoverage": usable / total_analyzed if total_analyzed else 0.0,
            "largestCaseAssetShare": max(asset_counts.values(), default=0) / usable if usable else None,
            "effectDirection": None, "status": "pending", "reason": "",
        }
        candidates.append(candidate)
        for item in scores:
            score_rows.append({"candidateId": candidate_id, **item})
    return candidates, score_rows


def build_transition_discovery(path: str | Path) -> dict[str, Any]:
    integrity = load_metric_integrity_summary(path)
    integrity_passed = integrity.get("status") == "passed"
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        _ensure_schema(connection)
        feature_contract = connection.execute(
            "SELECT * FROM transition_feature_contracts WHERE contract_version=?", (ACTIVE_CONTRACT_VERSION,)
        ).fetchone()
        if feature_contract is None or feature_contract["feature_contract_version"] != FEATURE_CONTRACT_VERSION:
            raise RuntimeError("Phase 6 requires the active Phase 5 feature contract.")
        latest_run = connection.execute(
            "SELECT MAX(run_id) FROM transition_feature_runs WHERE contract_version=?", (ACTIVE_CONTRACT_VERSION,)
        ).fetchone()[0]
        if latest_run is None:
            raise RuntimeError("Phase 6 requires at least one Phase 5 run.")
        prospective_start = connection.execute(
            "SELECT captured_at FROM transition_feature_runs WHERE contract_version=? AND run_id=?",
            (ACTIVE_CONTRACT_VERSION, feature_contract["prospective_start_run_id"]),
        ).fetchone()
        if prospective_start is None:
            raise RuntimeError("Phase 6 requires the prospective evidence boundary from Phase 5.")
        existing_contract = connection.execute(
            "SELECT * FROM transition_discovery_contracts WHERE contract_version=?", (ACTIVE_CONTRACT_VERSION,)
        ).fetchone()
        if existing_contract is not None and existing_contract["discovery_version"] != DISCOVERY_VERSION:
            archived_candidates = [dict(row) for row in connection.execute(
                "SELECT * FROM transition_discovery_candidates WHERE contract_version=? ORDER BY candidate_id",
                (ACTIVE_CONTRACT_VERSION,),
            )]
            score_count = connection.execute(
                "SELECT COUNT(*) FROM transition_discovery_event_scores WHERE contract_version=?",
                (ACTIVE_CONTRACT_VERSION,),
            ).fetchone()[0]
            connection.execute(
                """INSERT OR IGNORE INTO transition_discovery_archives(
                contract_version,discovery_version,archived_at,contract_json,candidates_json,event_score_count,reason)
                VALUES(?,?,?,?,?,?,?)""",
                (ACTIVE_CONTRACT_VERSION, existing_contract["discovery_version"], datetime.now(timezone.utc).isoformat(),
                 json.dumps(dict(existing_contract), separators=(",", ":")),
                 json.dumps(archived_candidates, separators=(",", ":")), score_count,
                 "Superseded by deterministic pre-freeze prospective learning blocks."),
            )
        validation_table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='transition_validation_candidates'"
        ).fetchone()
        frozen_at_by_candidate = {
            row["candidate_id"]: row["frozen_at"] for row in connection.execute(
                "SELECT candidate_id,frozen_at FROM transition_validation_candidates WHERE contract_version=?",
                (ACTIVE_CONTRACT_VERSION,),
            )
        } if validation_table else {}
        candidates: list[dict[str, Any]] = []
        score_rows: list[dict[str, Any]] = []
        for horizon in ("24h", "7d"):
            for direction in ("loser_to_winner", "winner_to_loser"):
                for lag in ANALYSIS_LAGS_MINUTES:
                    group, scores = _analyze_stratum(
                        connection, horizon, direction, lag, prospective_start["captured_at"], frozen_at_by_candidate
                    )
                    candidates.extend(group)
                    score_rows.extend(scores)
        families: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for candidate in candidates:
            families[(candidate["horizon"], candidate["direction"])].append(candidate)
        for family in families.values():
            _benjamini_hochberg(family)
        for candidate in candidates:
            score = candidate["discoveryScore"]
            candidate["effectDirection"] = "higher_before_transition" if score is not None and score > 0 else "lower_before_transition" if score is not None and score < 0 else None
            status, reason = _candidate_status(candidate, integrity_passed)
            candidate["status"], candidate["reason"] = status, reason

        now = datetime.now(timezone.utc).isoformat()
        method = {
            "analysisLagsMinutes": list(ANALYSIS_LAGS_MINUTES),
            "excludedMechanicalLagMinutes": MECHANICAL_BENCHMARK_LAG_MINUTES,
            "riskSet": "same horizon, direction, evidence class and lag-aligned timestamp; exactly one case",
            "effect": "case percentile among eligible unresolved episodes minus 0.5",
            "dependenceControl": f"equal-weighted {BLOCK_HOURS}h event-time block means",
            "folds": {"historicalDiscovery": FOLD_FRACTIONS[0], "historicalSelection": FOLD_FRACTIONS[1], "untouchedHistoricalHoldout": FOLD_FRACTIONS[2],
                      "preFreezeProspective": "fixed 6h blocks assigned discovery, discovery, selection in a repeating 2:1 sequence"},
            "multipleTesting": f"Benjamini-Hochberg within horizon/direction at q<={FDR_THRESHOLD}",
            "thresholds": {"minDiscoveryEvents": MIN_DISCOVERY_EVENTS, "minDiscoveryBlocks": MIN_DISCOVERY_BLOCKS,
                           "minSelectionEvents": MIN_SELECTION_EVENTS, "minSelectionBlocks": MIN_SELECTION_BLOCKS,
                           "minDiscoveryEffect": MIN_DISCOVERY_EFFECT, "minSelectionEffect": MIN_SELECTION_EFFECT,
                           "minCoverage": MIN_EVENT_COVERAGE, "maxSingleAssetShare": MAX_CASE_ASSET_SHARE},
            "holdoutPolicy": "Holdout event counts are recorded, but holdout feature scores are neither calculated nor stored.",
            "prospectivePolicy": "Before candidate freeze, live 6h blocks receive a value-blind 2:1 discovery/selection assignment. After freeze, later events are excluded from Phase 6 for that candidate and reserved for Phase 7.",
        }
        specs = [{"name": spec.name, "family": spec.family, "role": spec.role,
                  "requiresIntegrity": spec.requires_integrity, "promotable": spec.promotable} for spec in FEATURE_SPECS]
        connection.execute("DELETE FROM transition_discovery_event_scores WHERE contract_version=?", (ACTIVE_CONTRACT_VERSION,))
        connection.execute("DELETE FROM transition_discovery_candidates WHERE contract_version=?", (ACTIVE_CONTRACT_VERSION,))
        for candidate in candidates:
            connection.execute(
                """INSERT INTO transition_discovery_candidates(
                contract_version,discovery_version,candidate_id,horizon,direction,lag_minutes,feature_name,
                feature_family,research_role,promotable,discovery_events,discovery_blocks,discovery_score,
                discovery_ci_low,discovery_ci_high,discovery_p,discovery_q,selection_events,selection_blocks,
                selection_score,holdout_events,event_coverage,largest_case_asset_share,effect_direction,status,reason)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (ACTIVE_CONTRACT_VERSION, DISCOVERY_VERSION, candidate["candidateId"], candidate["horizon"],
                 candidate["direction"], candidate["lagMinutes"], candidate["featureName"], candidate["featureFamily"],
                 candidate["researchRole"], int(candidate["promotable"]), candidate["discoveryEvents"],
                 candidate["discoveryBlocks"], candidate["discoveryScore"], candidate["discoveryCiLow"],
                 candidate["discoveryCiHigh"], candidate["discoveryP"], candidate["discoveryQ"],
                 candidate["selectionEvents"], candidate["selectionBlocks"], candidate["selectionScore"],
                 candidate["holdoutEvents"], candidate["eventCoverage"], candidate["largestCaseAssetShare"],
                 candidate["effectDirection"], candidate["status"], candidate["reason"]),
            )
        for item in score_rows:
            connection.execute(
                """INSERT INTO transition_discovery_event_scores(
                contract_version,discovery_version,candidate_id,event_id,fold,block_at,case_cg_id,
                risk_set_members,case_percentile,centered_score) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (ACTIVE_CONTRACT_VERSION, DISCOVERY_VERSION, item["candidateId"], item["eventId"], item["fold"],
                 item["blockAt"], item["caseCgId"], item["riskSetMembers"], item["casePercentile"], item["score"]),
            )
        connection.execute(
            """INSERT OR REPLACE INTO transition_discovery_contracts(
            contract_version,discovery_version,feature_contract_version,built_at,source_latest_run_id,
            method_json,feature_specs_json,metric_integrity_status,status) VALUES(?,?,?,?,?,?,?,?,?)""",
            (ACTIVE_CONTRACT_VERSION, DISCOVERY_VERSION, FEATURE_CONTRACT_VERSION, now, latest_run,
             json.dumps(method, separators=(",", ":")), json.dumps(specs, separators=(",", ":")),
             integrity.get("status", "unknown"), "active"),
        )
        connection.commit()
        counts = Counter(candidate["status"] for candidate in candidates)
        return {"status": "complete", "candidates": len(candidates), "eventScores": len(score_rows),
                "candidateStatuses": dict(counts), "latestFeatureRunId": latest_run}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def refresh_transition_discovery_if_due(path: str | Path) -> dict[str, Any]:
    """Refresh once per new independent 6h block, or immediately after a version change."""
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        _ensure_schema(connection)
        contract = connection.execute(
            "SELECT discovery_version,source_latest_run_id FROM transition_discovery_contracts WHERE contract_version=?",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()
        latest = connection.execute(
            """SELECT run_id,captured_at FROM transition_feature_runs
            WHERE contract_version=? ORDER BY run_id DESC LIMIT 1""",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()
        if latest is None:
            raise RuntimeError("Phase 6 requires at least one Phase 5 run.")
        if contract is None or contract["discovery_version"] != DISCOVERY_VERSION:
            due = True
        else:
            prior = connection.execute(
                "SELECT captured_at FROM transition_feature_runs WHERE contract_version=? AND run_id=?",
                (ACTIVE_CONTRACT_VERSION, contract["source_latest_run_id"]),
            ).fetchone()
            due = prior is None or _block_at(prior["captured_at"]) != _block_at(latest["captured_at"])
    finally:
        connection.close()
    if due:
        return build_transition_discovery(path)
    return {"status": "current", "latestFeatureRunId": latest["run_id"],
            "refreshPolicy": "next independent six-hour block"}


def transition_discovery_summary(path: str | Path) -> dict[str, Any]:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        _ensure_schema(connection)
        contract = connection.execute(
            "SELECT * FROM transition_discovery_contracts WHERE contract_version=?", (ACTIVE_CONTRACT_VERSION,)
        ).fetchone()
        if contract is None:
            return {"status": "not_installed", "contractVersion": ACTIVE_CONTRACT_VERSION,
                    "discoveryVersion": DISCOVERY_VERSION}
        latest_feature = connection.execute(
            "SELECT MAX(run_id) FROM transition_feature_runs WHERE contract_version=?", (ACTIVE_CONTRACT_VERSION,)
        ).fetchone()[0]
        candidates = [dict(row) for row in connection.execute(
            """SELECT * FROM transition_discovery_candidates WHERE contract_version=?
            ORDER BY CASE status WHEN 'provisional' THEN 0 WHEN 'failed_selection' THEN 1
            WHEN 'failed_discovery' THEN 2 WHEN 'underpowered' THEN 3 ELSE 4 END,
            COALESCE(discovery_q,2),ABS(COALESCE(discovery_score,0)) DESC""", (ACTIVE_CONTRACT_VERSION,)
        )]
        counts = Counter(row["status"] for row in candidates)
        scored_events = connection.execute(
            "SELECT COUNT(*) FROM transition_discovery_event_scores WHERE contract_version=?", (ACTIVE_CONTRACT_VERSION,)
        ).fetchone()[0]
        expected_scores = sum(row["discovery_events"] + row["selection_events"] for row in candidates)
        prospective_scores = connection.execute(
            """SELECT COUNT(*) FROM transition_discovery_event_scores s
            JOIN token_transition_events e ON e.id=s.event_id AND e.contract_version=s.contract_version
            WHERE s.contract_version=? AND e.evidence_class='prospective'""",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()[0]
        validation_table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='transition_validation_candidates'"
        ).fetchone()
        post_freeze_scores = connection.execute(
            """SELECT COUNT(*) FROM transition_discovery_event_scores s
            JOIN token_transition_events e ON e.id=s.event_id AND e.contract_version=s.contract_version
            JOIN transition_validation_candidates v ON v.contract_version=s.contract_version AND v.candidate_id=s.candidate_id
            WHERE s.contract_version=? AND e.evidence_class='prospective' AND e.event_at>v.frozen_at""",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()[0] if validation_table else 0
        invalid_percentiles = connection.execute(
            """SELECT COUNT(*) FROM transition_discovery_event_scores
            WHERE contract_version=? AND (case_percentile<0 OR case_percentile>1 OR ABS(centered_score-(case_percentile-.5))>1e-12)""",
            (ACTIVE_CONTRACT_VERSION,),
        ).fetchone()[0]
        mechanical_lag_tests = connection.execute(
            "SELECT COUNT(*) FROM transition_discovery_candidates WHERE contract_version=? AND lag_minutes=?",
            (ACTIVE_CONTRACT_VERSION, MECHANICAL_BENCHMARK_LAG_MINUTES),
        ).fetchone()[0]
        integrity = {
            "scoreCountMatches": scored_events == expected_scores,
            "prospectiveLearningScoreRows": prospective_scores,
            "postFreezeLearningScoreRows": post_freeze_scores,
            "holdoutScoreRows": 0,
            "mechanicalLagTests": mechanical_lag_tests,
            "invalidCasePercentiles": invalid_percentiles,
        }
        live = all((integrity["scoreCountMatches"], post_freeze_scores == 0, mechanical_lag_tests == 0, invalid_percentiles == 0))
        method = json.loads(contract["method_json"])
        top = [{"candidateId": row["candidate_id"], "horizon": row["horizon"], "direction": row["direction"],
                "lagMinutes": row["lag_minutes"], "featureName": row["feature_name"], "featureFamily": row["feature_family"],
                "researchRole": row["research_role"], "discoveryEvents": row["discovery_events"],
                "discoveryBlocks": row["discovery_blocks"], "discoveryScore": row["discovery_score"],
                "discoveryQ": row["discovery_q"], "selectionEvents": row["selection_events"],
                "selectionBlocks": row["selection_blocks"], "selectionScore": row["selection_score"],
                "holdoutEvents": row["holdout_events"], "eventCoverage": row["event_coverage"],
                "largestCaseAssetShare": row["largest_case_asset_share"], "effectDirection": row["effect_direction"],
                "status": row["status"], "reason": row["reason"]} for row in candidates[:20]]
        return {
            "status": "live" if live else "integrity_failed",
            "contractVersion": contract["contract_version"], "discoveryVersion": contract["discovery_version"],
            "featureContractVersion": contract["feature_contract_version"], "builtAt": contract["built_at"],
            "sourceFeatureRunId": contract["source_latest_run_id"], "latestFeatureRunId": latest_feature,
            "metricIntegrityStatus": contract["metric_integrity_status"], "tests": len(candidates),
            "storedDiscoverySelectionScores": scored_events, "candidateStatuses": dict(counts),
            "provisionalCandidates": counts.get("provisional", 0), "method": method, "topCandidates": top,
            "integrity": integrity,
            "historicalDiscoveryFrozen": True, "holdoutOpened": False,
            "prospectiveUsed": prospective_scores > 0,
            "prospectiveLearningScores": prospective_scores,
            "researchBoundary": "Pre-freeze live blocks may strengthen candidate generation. After freeze, later events are reserved exclusively for Phase 7 validation.",
        }
    finally:
        connection.close()

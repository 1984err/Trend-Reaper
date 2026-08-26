from __future__ import annotations

import json
import math
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from .prospective_scenarios import SCHEMA as PROSPECTIVE_SCHEMA
from .retrospective import DATASET as RETROSPECTIVE_DATASET, RETROSPECTIVE_SCHEMA, RULE_VERSION as RETROSPECTIVE_RULE_VERSION


MODEL_VERSION = "walk_forward_logistic_v5_24h_7d_2pct_1pct"
FEATURES = ("signal_rank", "signal_change_1h", "signal_change_24h", "signal_change_7d", "log_cg_volume", "log_hl_volume", "log_open_interest", "funding", "premium", "btc_return_24h", "btc_return_7d", "btc_ema_regime")
SETUPS = tuple(
    (f"{key}_{window}", f"{label} · {window}", f"{side}_{window}", direction)
    for window in ("24h", "7d")
    for key, label, side, direction in (
        ("winner_continuation_long", "Winner continuation long", "winner", 1),
        ("winner_reversal_short", "Winner reversal short", "winner", -1),
        ("loser_rebound_long", "Loser rebound long", "loser", 1),
        ("loser_continuation_short", "Loser continuation short", "loser", -1),
    )
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS learning_runs (
 id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, model_version TEXT NOT NULL,
 target_pct REAL NOT NULL, stop_pct REAL NOT NULL, hold_hours INTEGER NOT NULL,
 report_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_learning_runs_created ON learning_runs(created_at);
CREATE TABLE IF NOT EXISTS strategy_registry (
 strategy TEXT PRIMARY KEY, label TEXT NOT NULL, model_version TEXT NOT NULL,
 status TEXT NOT NULL, updated_at TEXT NOT NULL, evidence_count INTEGER NOT NULL,
 auc REAL, baseline_return REAL, selected_return REAL, recent_return REAL,
 report_json TEXT NOT NULL
);
"""


def _simulate(bars: list[list[Any]], direction: int, target_pct: float, stop_pct: float, hours: int) -> tuple[float, str]:
    path = bars[:hours]
    if not path:
        return 0.0, "missing"
    entry = float(path[0][1])
    target = entry * (1 + direction * target_pct / 100)
    stop = entry * (1 - direction * stop_pct / 100)
    exit_price, reason = float(path[-1][4]), "time"
    for _, _, high, low, _ in path:
        stop_hit = float(low) <= stop if direction == 1 else float(high) >= stop
        target_hit = float(high) >= target if direction == 1 else float(low) <= target
        if stop_hit:
            exit_price, reason = stop, "stop"
            break
        if target_hit:
            exit_price, reason = target, "target"
            break
    return direction * (exit_price / entry - 1) - 0.001, reason


def _features(row: dict[str, Any]) -> list[float]:
    return [
        float(row.get("signal_rank") or 0),
        _number(row.get("signal_change_1h")),
        _number(row.get("signal_change_24h")),
        _number(row.get("signal_change_7d")),
        math.log1p(max(0.0, _number(row.get("cg_volume")))),
        math.log1p(max(0.0, _number(row.get("hl_day_notional_volume")))),
        math.log1p(max(0.0, _number(row.get("hl_open_interest")))),
        _number(row.get("hl_funding")),
        _number(row.get("hl_premium")),
        _number(row.get("btc_return_24h")),
        _number(row.get("btc_return_7d")),
        1.0 if row.get("btc_ema_regime") == "bull" else (-1.0 if row.get("btc_ema_regime") == "bear" else float("nan")),
    ]


def _number(value: Any) -> float:
    try:
        number = float(value)
        return number if math.isfinite(number) else float("nan")
    except (TypeError, ValueError):
        return float("nan")


def _fit(train_x: np.ndarray, train_y: np.ndarray) -> dict[str, Any]:
    medians = np.array([np.median(column[np.isfinite(column)]) if np.isfinite(column).any() else 0.0 for column in train_x.T])
    x = np.where(np.isnan(train_x), medians, train_x)
    means, scales = x.mean(axis=0), x.std(axis=0)
    scales = np.where(scales < 1e-9, 1.0, scales)
    z = (x - means) / scales
    weights = np.zeros(z.shape[1] + 1)
    for _ in range(350):
        logits = np.clip(weights[0] + z @ weights[1:], -30, 30)
        probabilities = 1 / (1 + np.exp(-logits))
        error = probabilities - train_y
        gradient = np.r_[error.mean(), z.T @ error / len(z) + 0.03 * weights[1:]]
        weights -= 0.08 * gradient
    return {"medians": medians, "means": means, "scales": scales, "weights": weights}


def _predict(model: dict[str, Any], values: np.ndarray) -> np.ndarray:
    x = np.where(np.isnan(values), model["medians"], values)
    z = (x - model["means"]) / model["scales"]
    logits = np.clip(model["weights"][0] + z @ model["weights"][1:], -30, 30)
    return 1 / (1 + np.exp(-logits))


def _auc(labels: np.ndarray, scores: np.ndarray) -> float | None:
    positive_count, negative_count = int(np.sum(labels == 1)), int(np.sum(labels == 0))
    if not positive_count or not negative_count:
        return None
    order = np.argsort(scores, kind="mergesort")
    sorted_scores = scores[order]
    ranks = np.empty(len(scores), dtype=float)
    start = 0
    while start < len(scores):
        stop = start + 1
        while stop < len(scores) and sorted_scores[stop] == sorted_scores[start]:
            stop += 1
        ranks[order[start:stop]] = (start + 1 + stop) / 2
        start = stop
    positive_rank_sum = float(ranks[labels == 1].sum())
    return (positive_rank_sum - positive_count * (positive_count + 1) / 2) / (positive_count * negative_count)


def _profit_factor(returns: np.ndarray) -> float | None:
    wins, losses = returns[returns > 0].sum(), abs(returns[returns < 0].sum())
    return float(wins / losses) if losses else None


def _load_signals(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    connection.executescript(RETROSPECTIVE_SCHEMA)
    connection.executescript(PROSPECTIVE_SCHEMA)
    connection.row_factory = sqlite3.Row
    rows = connection.execute(
        """SELECT 'backfill' source,signal_side,coin,signal_time,signal_rank,signal_change_1h,
                  signal_change_24h,signal_change_7d,cg_volume,hl_day_notional_volume,
                  NULL hl_open_interest,NULL hl_funding,NULL hl_premium,NULL btc_return_24h,NULL btc_return_7d,NULL btc_ema_regime,bars_json
           FROM retrospective_signals WHERE dataset=? AND rule_version=?
           UNION ALL
           SELECT 'prospective',signal_side,coin,signal_time,signal_rank,signal_change_1h,
                  signal_change_24h,signal_change_7d,cg_volume,hl_day_notional_volume,
                  hl_open_interest,hl_funding,hl_premium,btc_return_24h,btc_return_7d,btc_ema_regime,bars_json
           FROM prospective_scenario_signals WHERE bars_json IS NOT NULL
           ORDER BY signal_time"""
    , (RETROSPECTIVE_DATASET, RETROSPECTIVE_RULE_VERSION)).fetchall()
    return [{**dict(row), "bars": json.loads(row["bars_json"])} for row in rows]


def _regime(row: dict[str, Any], volume_median: float) -> str:
    trend = "trend_up" if _number(row.get("signal_change_7d")) > 0 else "trend_down"
    intensity = "extreme" if abs(_number(row.get("signal_change_24h"))) >= 15 else "normal"
    liquidity = "liquid" if _number(row.get("hl_day_notional_volume")) >= volume_median else "thin"
    return f"{trend}/{intensity}/{liquidity}"


def run_learning_engine(database: str | Path, *, target_pct: float = 2, stop_pct: float = 1, hold_hours: int = 72) -> dict[str, Any]:
    created_at = datetime.now(timezone.utc).isoformat()
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(SCHEMA)
        signals = _load_signals(connection)
        reports = []
        for strategy, label, side, direction in SETUPS:
            side_rows = [row for row in signals if row["signal_side"] == side and row["bars"]]
            volume_values = [_number(row.get("hl_day_notional_volume")) for row in side_rows]
            volume_values = [value for value in volume_values if math.isfinite(value)]
            volume_median = float(np.median(volume_values)) if volume_values else 0.0
            records = []
            for row in side_rows:
                result, reason = _simulate(row["bars"], direction, target_pct, stop_pct, hold_hours)
                if reason == "time":
                    continue
                records.append({**row, "return": result, "reason": reason, "profitable": int(reason == "target"), "regime": _regime(row, volume_median)})
            report = _walk_forward_report(strategy, label, direction, records)
            reports.append(report)
            stored_report = {key: value for key, value in report.items() if key != "_model"}
            connection.execute(
                """INSERT INTO strategy_registry VALUES (?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(strategy) DO UPDATE SET label=excluded.label,model_version=excluded.model_version,
                   status=excluded.status,updated_at=excluded.updated_at,evidence_count=excluded.evidence_count,
                   auc=excluded.auc,baseline_return=excluded.baseline_return,selected_return=excluded.selected_return,
                   recent_return=excluded.recent_return,report_json=excluded.report_json""",
                (strategy, label, MODEL_VERSION, report["status"], created_at, report["evidenceCount"], report["auc"],
                 report["baselineReturn"], report["selectedReturn"], report["recentReturn"], json.dumps(stored_report, separators=(",", ":"))),
            )
        gameplan = _score_latest(connection, reports)
        payload = {"generatedAt": created_at, "modelVersion": MODEL_VERSION, "objective": "target_before_stop_at_minimum_2_to_1_reward_risk_and_50_percent_win_rate", "strategies": reports, "gameplan": gameplan,
                   "guardrails": ["Models cannot activate alerts or place trades.", "Only walk-forward results affect support status.", "New models remain challengers until approved."]}
        connection.execute("INSERT INTO learning_runs(created_at,model_version,target_pct,stop_pct,hold_hours,report_json) VALUES (?,?,?,?,?,?)",
                           (created_at, MODEL_VERSION, target_pct, stop_pct, hold_hours, json.dumps(payload, separators=(",", ":"))))
        connection.execute("DELETE FROM learning_runs WHERE id NOT IN (SELECT id FROM learning_runs ORDER BY id DESC LIMIT 200)")
        connection.execute("PRAGMA optimize")
        connection.commit()
    return payload


def _walk_forward_report(strategy: str, label: str, direction: int, records: list[dict[str, Any]]) -> dict[str, Any]:
    minimum = 60
    block = max(20, len(records) // 8)
    predictions: list[float] = []
    test_records: list[dict[str, Any]] = []
    x = np.array([_features(row) for row in records], dtype=float) if records else np.empty((0, len(FEATURES)))
    y = np.array([row["profitable"] for row in records], dtype=float)
    for start in range(minimum, len(records), block):
        stop = min(len(records), start + block)
        if len(set(y[:start])) < 2:
            continue
        model = _fit(x[:start], y[:start])
        predictions.extend(_predict(model, x[start:stop]).tolist())
        test_records.extend(records[start:stop])
    returns = np.array([row["return"] for row in test_records])
    labels = np.array([row["profitable"] for row in test_records])
    scores = np.array(predictions)
    auc = _auc(labels, scores) if len(scores) else None
    threshold = float(np.quantile(scores, .75)) if len(scores) else None
    selected = returns[scores >= threshold] if threshold is not None else np.array([])
    prospective_mask = np.array([row["source"] == "prospective" for row in test_records], dtype=bool)
    prospective_returns = returns[prospective_mask]
    prospective_selected = returns[prospective_mask & (scores >= threshold)] if threshold is not None else np.array([])
    recent = returns[-20:]
    baseline_return = float(returns.mean()) if len(returns) else None
    selected_return = float(selected.mean()) if len(selected) else None
    recent_return = float(recent.mean()) if len(recent) else None
    selected_win_rate = float(np.mean(selected > 0)) if len(selected) else 0.0
    prospective_win_rate = float(np.mean(prospective_selected > 0)) if len(prospective_selected) else 0.0
    supported = len(returns) >= 60 and len(prospective_returns) >= 30 and len(prospective_selected) >= 10 and (auc or 0) >= .53 and selected_win_rate >= .50 and prospective_win_rate >= .50 and (_profit_factor(selected) or 0) > 1
    status = "supported_challenger" if supported else ("collecting" if len(returns) < 60 else ("collecting_prospective" if len(prospective_returns) < 30 else "not_supported"))
    regimes = []
    for regime in sorted({row["regime"] for row in test_records}):
        values = np.array([row["return"] for row in test_records if row["regime"] == regime])
        if len(values) >= 10:
            regimes.append({"regime": regime, "trades": len(values), "averageReturn": float(values.mean()), "winRate": float(np.mean(values > 0)), "profitFactor": _profit_factor(values)})
    regimes.sort(key=lambda item: (item["averageReturn"], item["trades"]), reverse=True)
    final_model = _fit(x, y) if len(records) >= minimum and len(set(y)) > 1 else None
    coefficients = []
    if final_model:
        coefficients = [{"feature": feature, "coefficient": float(value)} for feature, value in zip(FEATURES, final_model["weights"][1:], strict=True)]
        coefficients.sort(key=lambda item: abs(item["coefficient"]), reverse=True)
    return {"strategy": strategy, "label": label, "direction": direction, "status": status, "evidenceCount": len(records), "outOfSampleCount": len(returns), "auc": auc,
            "baselineReturn": baseline_return, "selectedReturn": selected_return, "selectedTrades": len(selected), "selectedProfitFactor": _profit_factor(selected), "prospectiveCount": len(prospective_returns), "prospectiveReturn": float(prospective_returns.mean()) if len(prospective_returns) else None, "prospectiveSelectedCount": len(prospective_selected), "prospectiveSelectedReturn": float(prospective_selected.mean()) if len(prospective_selected) else None, "recentReturn": recent_return,
            "drift": None if baseline_return is None or recent_return is None else recent_return - baseline_return, "probabilityThreshold": threshold, "features": list(FEATURES), "coefficients": coefficients[:6], "regimes": regimes[:6],
            "_model": final_model}


def _score_latest(connection: sqlite3.Connection, reports: list[dict[str, Any]]) -> list[dict[str, Any]]:
    connection.row_factory = sqlite3.Row
    run = connection.execute("SELECT MAX(id) FROM snapshot_runs WHERE matched_count>0").fetchone()[0]
    raw_rows = [dict(row) for row in connection.execute("""SELECT coin,change_1h signal_change_1h,change_24h signal_change_24h,change_7d signal_change_7d,total_volume cg_volume,hl_day_notional_volume FROM extremes WHERE run_id=?""", (run,))]
    rows = list({row["coin"]: row for row in raw_rows}.values())
    output = []
    for report in reports:
        model = report.pop("_model", None)
        if not model or report["status"] != "supported_challenger":
            continue
        side = "winner" if report["strategy"].startswith("winner") else "loser"
        window = "7d" if report["strategy"].endswith("_7d") else "24h"
        field = "signal_change_7d" if window == "7d" else "signal_change_24h"
        candidates = [row for row in rows if row.get(field) is not None and (float(row[field]) > 0 if side == "winner" else float(row[field]) < 0)]
        candidates.sort(key=lambda row: float(row[field]), reverse=side == "winner")
        candidates = [{**row, "signal_rank": rank} for rank, row in enumerate(candidates[:50], 1)]
        if not candidates:
            continue
        scores = _predict(model, np.array([_features(row) for row in candidates], dtype=float))
        for row, score in zip(candidates, scores, strict=True):
            if score < max(.5, report.get("probabilityThreshold") or 1):
                continue
            output.append({"strategy": report["strategy"], "label": report["label"], "status": report["status"], "coin": row["coin"], "direction": report["direction"], "probability": float(score), "rank": row["signal_rank"], "change24h": row["signal_change_24h"], "researchOnly": True})
    output.sort(key=lambda item: item["probability"], reverse=True)
    return output[:20]


def latest_learning_report(database: str | Path) -> dict[str, Any] | None:
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(SCHEMA)
        row = connection.execute("SELECT report_json FROM learning_runs ORDER BY id DESC LIMIT 1").fetchone()
    return json.loads(row[0]) if row else None

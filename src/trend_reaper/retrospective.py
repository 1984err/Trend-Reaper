from __future__ import annotations

import sqlite3
import json
from contextlib import closing
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import pandas as pd


DATASET = "retrospective_current_matched_universe_v2"
RULE_VERSION = "directional_24h_7d_v4"
CATALOG_RANK_LIMIT = 50

RETROSPECTIVE_SCHEMA = """
CREATE TABLE IF NOT EXISTS retrospective_trades (
    id INTEGER PRIMARY KEY,
    dataset TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    strategy TEXT NOT NULL,
    signal_side TEXT NOT NULL,
    coin TEXT NOT NULL,
    signal_time TEXT NOT NULL,
    signal_rank INTEGER NOT NULL,
    signal_change_1h REAL,
    signal_change_24h REAL NOT NULL,
    signal_change_7d REAL,
    cg_volume REAL,
    hl_day_notional_volume REAL,
    btc_ema_regime TEXT,
    direction INTEGER NOT NULL,
    entry_time TEXT NOT NULL,
    entry_price REAL NOT NULL,
    stop_price REAL NOT NULL,
    target_price REAL NOT NULL,
    exit_time TEXT NOT NULL,
    exit_price REAL NOT NULL,
    exit_reason TEXT NOT NULL,
    notional REAL NOT NULL,
    pnl REAL NOT NULL,
    return_pct REAL NOT NULL,
    ambiguous_bar INTEGER NOT NULL DEFAULT 0,
    UNIQUE(dataset, rule_version, strategy, coin, signal_time)
);
CREATE INDEX IF NOT EXISTS idx_retrospective_strategy_time
ON retrospective_trades(dataset, strategy, signal_time);
CREATE TABLE IF NOT EXISTS retrospective_signals (
    id INTEGER PRIMARY KEY,
    dataset TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    signal_side TEXT NOT NULL,
    coin TEXT NOT NULL,
    signal_time TEXT NOT NULL,
    signal_rank INTEGER NOT NULL,
    signal_change_1h REAL,
    signal_change_24h REAL NOT NULL,
    signal_change_7d REAL,
    cg_volume REAL,
    hl_day_notional_volume REAL,
    bars_json TEXT NOT NULL,
    UNIQUE(dataset, rule_version, signal_side, coin, signal_time)
);
"""


@dataclass(frozen=True)
class RetrospectiveSignal:
    coin: str
    side: str
    rank: int
    signal_time: pd.Timestamp
    change_1h: float | None
    change_24h: float
    change_7d: float | None
    cg_volume: float | None
    hl_day_notional_volume: float | None
    btc_ema_regime: str | None


def prepare_history(cg: pd.DataFrame, hl: pd.DataFrame) -> pd.DataFrame:
    """Align hourly source data and calculate only information known at each hour."""
    cg = cg.sort_index().copy()
    hl = hl.sort_index().copy()
    cg.index = pd.to_datetime(cg.index, utc=True).floor("h")
    hl.index = pd.to_datetime(hl.index, utc=True).floor("h")
    cg = cg[~cg.index.duplicated(keep="last")]
    hl = hl[~hl.index.duplicated(keep="last")]
    frame = hl.join(cg[["cg_price", "cg_volume"]], how="inner")
    frame["change_1h"] = frame.cg_price.pct_change(1, fill_method=None) * 100
    frame["change_24h"] = frame.cg_price.pct_change(24, fill_method=None) * 100
    frame["change_7d"] = frame.cg_price.pct_change(168, fill_method=None) * 100
    frame["hl_day_notional_volume"] = (frame.close * frame.volume).rolling(24, min_periods=24).sum()
    return frame


def signals_for_hour(histories: dict[str, pd.DataFrame], when: pd.Timestamp) -> list[RetrospectiveSignal]:
    rows: list[dict] = []
    for coin, frame in histories.items():
        if when not in frame.index:
            continue
        row = frame.loc[when]
        if pd.isna(row.change_24h):
            continue
        rows.append({"coin": coin, **row.to_dict()})
    if not rows:
        return []
    table = pd.DataFrame(rows)
    output: list[RetrospectiveSignal] = []
    for window, field in (("24h", "change_24h"), ("7d", "change_7d")):
        known = table[field].notna()
        for side, ascending, predicate in (("loser", True, known & (table[field] < 0)), ("winner", False, known & (table[field] > 0))):
            ranked = table.loc[predicate].sort_values(field, ascending=ascending).head(CATALOG_RANK_LIMIT).reset_index(drop=True)
            for rank, row in ranked.iterrows():
                output.append(RetrospectiveSignal(
                    coin=row.coin, side=f"{side}_{window}", rank=rank + 1, signal_time=when,
                    change_1h=_optional(row.change_1h), change_24h=float(row.change_24h),
                    change_7d=_optional(row.change_7d), cg_volume=_optional(row.cg_volume),
                    hl_day_notional_volume=_optional(row.hl_day_notional_volume), btc_ema_regime=None,
                ))
    return output


def simulate_signal(signal: RetrospectiveSignal, frame: pd.DataFrame, direction: int, *, notional: float = 100.0) -> dict | None:
    future = frame.loc[frame.index > signal.signal_time].head(72)
    if future.empty:
        return None
    entry_time, first = next(iter(future.iterrows()))
    entry = float(first.open)
    stop = entry * (1 - .01 if direction == 1 else 1 + .01)
    target = entry * (1 + .02 if direction == 1 else 1 - .02)
    exit_time, exit_price, reason, ambiguous = future.index[-1], float(future.iloc[-1].close), "time", 0
    for when, bar in future.iterrows():
        stop_hit = float(bar.low) <= stop if direction == 1 else float(bar.high) >= stop
        target_hit = float(bar.high) >= target if direction == 1 else float(bar.low) <= target
        if stop_hit and target_hit:
            exit_time, exit_price, reason, ambiguous = when, stop, "stop", 1
            break
        if stop_hit:
            exit_time, exit_price, reason = when, stop, "stop"
            break
        if target_hit:
            exit_time, exit_price, reason = when, target, "target"
            break
    net_return = direction * (exit_price / entry - 1) - .001
    return {
        "entry_time": entry_time.isoformat(), "entry_price": entry, "stop_price": stop,
        "target_price": target, "exit_time": exit_time.isoformat(), "exit_price": exit_price,
        "exit_reason": reason, "notional": notional, "pnl": notional * net_return,
        "return_pct": net_return, "ambiguous_bar": ambiguous,
    }


def reconstruct_signals(histories: dict[str, pd.DataFrame]) -> list[tuple[RetrospectiveSignal, pd.DataFrame]]:
    if not histories:
        return []
    hours = sorted(set().union(*(set(frame.index) for frame in histories.values())))
    last_seen: dict[tuple[str, str], pd.Timestamp] = {}
    signals: list[tuple[RetrospectiveSignal, pd.DataFrame]] = []
    for when in hours:
        for signal in signals_for_hour(histories, when):
            key = (signal.coin, signal.side)
            if key in last_seen and when < last_seen[key] + timedelta(hours=24):
                continue
            last_seen[key] = when
            future = histories[signal.coin].loc[histories[signal.coin].index > when].head(72)
            if not future.empty:
                signals.append((signal, future))
    return signals


def reconstruct_trades(histories: dict[str, pd.DataFrame]) -> list[dict]:
    trades: list[dict] = []
    experiments = {}
    for window in ("24h", "7d"):
        experiments[f"loser_{window}"] = ((f"loser_rebound_long_{window}", 1), (f"loser_continuation_short_{window}", -1))
        experiments[f"winner_{window}"] = ((f"winner_continuation_long_{window}", 1), (f"winner_reversal_short_{window}", -1))
    for signal, _future in reconstruct_signals(histories):
        for strategy, direction in experiments[signal.side]:
            outcome = simulate_signal(signal, histories[signal.coin], direction)
            if outcome:
                trades.append({**signal.__dict__, "strategy": strategy, "direction": direction, **outcome})
    return trades


def save_retrospective_signals(database: str | Path, signals: list[tuple[RetrospectiveSignal, pd.DataFrame]]) -> int:
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(RETROSPECTIVE_SCHEMA)
        before = connection.total_changes
        for signal, future in signals:
            bars = [[when.isoformat(), float(row.open), float(row.high), float(row.low), float(row.close)]
                    for when, row in future.iterrows()]
            connection.execute(
                """INSERT OR REPLACE INTO retrospective_signals
                (dataset,rule_version,signal_side,coin,signal_time,signal_rank,signal_change_1h,
                 signal_change_24h,signal_change_7d,cg_volume,hl_day_notional_volume,bars_json)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (DATASET, RULE_VERSION, signal.side, signal.coin, signal.signal_time.isoformat(),
                 signal.rank, signal.change_1h, signal.change_24h, signal.change_7d,
                 signal.cg_volume, signal.hl_day_notional_volume, json.dumps(bars, separators=(",", ":"))),
            )
        connection.commit()
        return connection.total_changes - before


def save_retrospective(database: str | Path, trades: list[dict]) -> int:
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(RETROSPECTIVE_SCHEMA)
        before = connection.total_changes
        for trade in trades:
            connection.execute(
                """INSERT OR IGNORE INTO retrospective_trades
                (dataset,rule_version,strategy,signal_side,coin,signal_time,signal_rank,
                 signal_change_1h,signal_change_24h,signal_change_7d,cg_volume,hl_day_notional_volume,
                 btc_ema_regime,direction,entry_time,entry_price,stop_price,target_price,exit_time,
                 exit_price,exit_reason,notional,pnl,return_pct,ambiguous_bar)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (DATASET, RULE_VERSION, trade["strategy"], trade["side"], trade["coin"],
                 trade["signal_time"].isoformat(), trade["rank"], trade["change_1h"],
                 trade["change_24h"], trade["change_7d"], trade["cg_volume"],
                 trade["hl_day_notional_volume"], trade["btc_ema_regime"], trade["direction"],
                 trade["entry_time"], trade["entry_price"], trade["stop_price"], trade["target_price"],
                 trade["exit_time"], trade["exit_price"], trade["exit_reason"], trade["notional"],
                 trade["pnl"], trade["return_pct"], trade["ambiguous_bar"]),
            )
        connection.commit()
        return connection.total_changes - before


def _optional(value) -> float | None:
    return None if pd.isna(value) else float(value)

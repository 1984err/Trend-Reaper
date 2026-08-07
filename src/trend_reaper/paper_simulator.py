from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path


PAPER_SCHEMA = """
CREATE TABLE IF NOT EXISTS paper_trades (
    id INTEGER PRIMARY KEY,
    strategy TEXT NOT NULL,
    coin TEXT NOT NULL,
    signal_run_id INTEGER NOT NULL,
    signal_time TEXT NOT NULL,
    signal_rank INTEGER NOT NULL,
    signal_change_24h REAL NOT NULL,
    status TEXT NOT NULL,
    direction INTEGER NOT NULL,
    entry_run_id INTEGER,
    entry_time TEXT,
    entry_price REAL,
    stop_price REAL,
    target_price REAL,
    exit_run_id INTEGER,
    exit_time TEXT,
    exit_price REAL,
    exit_reason TEXT,
    notional REAL NOT NULL,
    pnl REAL,
    return_pct REAL,
    UNIQUE(strategy, coin, signal_run_id)
);
CREATE INDEX IF NOT EXISTS idx_paper_trades_status ON paper_trades(status);
CREATE INDEX IF NOT EXISTS idx_paper_trades_coin_time ON paper_trades(coin, signal_time);
"""


def update_probe_simulator(
    database: str | Path,
    run_id: int,
    *,
    loser_rank_limit: int = 20,
    loss_threshold_pct: float = -8.0,
    min_coingecko_volume: float = 10_000_000.0,
    min_hyperliquid_volume: float = 1_000_000.0,
    stop_pct: float = 0.08,
    target_pct: float = 0.05,
    max_holding_hours: int = 72,
    notional: float = 100.0,
    fee_bps_per_side: float = 5.0,
) -> dict[str, int]:
    counts = {"opened": 0, "closed": 0, "pending": 0}
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(PAPER_SCHEMA)
        latest = connection.execute(
            "SELECT captured_at FROM snapshot_runs WHERE id = ?", (run_id,)
        ).fetchone()
        if latest is None:
            return counts
        now_text = latest[0]
        now = datetime.fromisoformat(now_text)
        prices = dict(
            connection.execute(
                """SELECT coin, MAX(COALESCE(hl_mark_price, hl_mid_price))
                   FROM extremes WHERE run_id = ? GROUP BY coin""",
                (run_id,),
            ).fetchall()
        )

        pending = connection.execute(
            "SELECT id, direction, coin FROM paper_trades WHERE status = 'pending' AND signal_run_id < ?",
            (run_id,),
        ).fetchall()
        for trade_id, direction, coin in pending:
            price = prices.get(coin)
            if not price:
                continue
            stop = price * (1 - stop_pct if direction == 1 else 1 + stop_pct)
            target = price * (1 + target_pct if direction == 1 else 1 - target_pct)
            connection.execute(
                """UPDATE paper_trades SET status='open', entry_run_id=?, entry_time=?,
                   entry_price=?, stop_price=?, target_price=? WHERE id=?""",
                (run_id, now_text, price, stop, target, trade_id),
            )
            counts["opened"] += 1

        open_trades = connection.execute(
            """SELECT id, direction, coin, entry_time, entry_price, stop_price, target_price, notional
               FROM paper_trades WHERE status='open'"""
        ).fetchall()
        for trade_id, direction, coin, entry_time, entry, stop, target, trade_notional in open_trades:
            price = prices.get(coin)
            if not price:
                continue
            held_too_long = now >= datetime.fromisoformat(entry_time) + timedelta(hours=max_holding_hours)
            reason = None
            if direction == 1 and price <= stop or direction == -1 and price >= stop:
                reason = "stop"
            elif direction == 1 and price >= target or direction == -1 and price <= target:
                reason = "target"
            elif held_too_long:
                reason = "time"
            if reason is None:
                continue
            gross_return = direction * (price / entry - 1)
            net_return = gross_return - 2 * fee_bps_per_side / 10_000
            pnl = trade_notional * net_return
            connection.execute(
                """UPDATE paper_trades SET status='closed', exit_run_id=?, exit_time=?, exit_price=?,
                   exit_reason=?, pnl=?, return_pct=? WHERE id=?""",
                (run_id, now_text, price, reason, pnl, net_return, trade_id),
            )
            counts["closed"] += 1

        cutoff = (now - timedelta(hours=24)).astimezone(timezone.utc).isoformat()
        candidates = connection.execute(
            """SELECT coin, extreme_rank, change_24h
               FROM extremes
               WHERE run_id=? AND side='loser' AND extreme_rank<=? AND change_24h<=?
                 AND COALESCE(total_volume,0)>=? AND COALESCE(hl_day_notional_volume,0)>=?
               ORDER BY extreme_rank""",
            (run_id, loser_rank_limit, loss_threshold_pct, min_coingecko_volume, min_hyperliquid_volume),
        ).fetchall()
        for coin, rank, change_24h in candidates:
            recently_seen = connection.execute(
                "SELECT 1 FROM paper_trades WHERE coin=? AND signal_time>=? LIMIT 1", (coin, cutoff)
            ).fetchone()
            if recently_seen:
                continue
            for strategy, direction in (("loser_rebound_long", 1), ("loser_continuation_short", -1)):
                connection.execute(
                    """INSERT OR IGNORE INTO paper_trades
                       (strategy,coin,signal_run_id,signal_time,signal_rank,signal_change_24h,status,direction,notional)
                       VALUES (?,?,?,?,?,?,'pending',?,?)""",
                    (strategy, coin, run_id, now_text, rank, change_24h, direction, notional),
                )
                counts["pending"] += 1
        connection.commit()
    return counts


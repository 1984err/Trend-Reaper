from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshot_runs (
    id INTEGER PRIMARY KEY,
    captured_at TEXT NOT NULL,
    coingecko_count INTEGER NOT NULL,
    hyperliquid_count INTEGER NOT NULL,
    matched_count INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS extremes (
    run_id INTEGER NOT NULL,
    captured_at TEXT NOT NULL,
    side TEXT NOT NULL,
    extreme_rank INTEGER NOT NULL,
    coin TEXT NOT NULL,
    cg_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    change_1h REAL,
    change_24h REAL,
    change_7d REAL,
    market_cap_rank INTEGER,
    market_cap REAL,
    total_volume REAL,
    cg_price REAL,
    hl_mark_price REAL,
    hl_mid_price REAL,
    hl_previous_day_price REAL,
    hl_day_notional_volume REAL,
    hl_open_interest REAL,
    hl_funding REAL,
    hl_premium REAL,
    multiplier REAL,
    match_confidence TEXT,
    raw_json TEXT NOT NULL,
    PRIMARY KEY (run_id, side, extreme_rank),
    FOREIGN KEY (run_id) REFERENCES snapshot_runs(id)
);
CREATE INDEX IF NOT EXISTS idx_extremes_coin_time ON extremes(coin, captured_at);
CREATE TABLE IF NOT EXISTS market_context (
    run_id INTEGER PRIMARY KEY,
    captured_at TEXT NOT NULL,
    btc_price REAL,
    btc_return_24h REAL,
    btc_return_7d REAL,
    btc_ema50_4h REAL,
    btc_ema200_4h REAL,
    btc_ema_regime TEXT,
    sp500_close REAL,
    sp500_return_1d REAL,
    sp500_return_5d REAL,
    sp500_sma50 REAL,
    sp500_sma200 REAL,
    sp500_sma_regime TEXT,
    vix_level REAL,
    vix_change_1d REAL,
    us10y_level REAL,
    us10y_change_5d REAL,
    raw_json TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES snapshot_runs(id)
);
CREATE TABLE IF NOT EXISTS forward_outcomes (
    source_run_id INTEGER NOT NULL,
    source_side TEXT NOT NULL,
    source_rank INTEGER NOT NULL,
    coin TEXT NOT NULL,
    horizon_hours INTEGER NOT NULL,
    target_at TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    source_price REAL NOT NULL,
    forward_price REAL NOT NULL,
    forward_return REAL NOT NULL,
    PRIMARY KEY (source_run_id, source_side, source_rank, horizon_hours)
);
"""


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    return float(value)


def save_snapshot(
    path: str | Path,
    cg_count: int,
    hl_count: int,
    ranked: list[dict[str, Any]],
    captured_at: datetime | None = None,
) -> int:
    database = Path(path)
    database.parent.mkdir(parents=True, exist_ok=True)
    captured_at_text = (captured_at or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(SCHEMA)
        cursor = connection.execute(
            "INSERT INTO snapshot_runs(captured_at, coingecko_count, hyperliquid_count, matched_count) VALUES (?, ?, ?, ?)",
            (captured_at_text, cg_count, hl_count, len({item["coin"] for item in ranked})),
        )
        run_id = int(cursor.lastrowid)
        rows = []
        for item in ranked:
            rows.append(
                (
                    run_id, captured_at_text, item["side"], item["extreme_rank"], item["coin"], item["cg_id"], item["symbol"],
                    _number(item.get("change_1h")), _number(item.get("change_24h")), _number(item.get("change_7d")),
                    item.get("market_cap_rank"), _number(item.get("market_cap")), _number(item.get("total_volume")),
                    _number(item.get("cg_price")), _number(item.get("hl_mark_price")), _number(item.get("hl_mid_price")),
                    _number(item.get("hl_previous_day_price")), _number(item.get("hl_day_notional_volume")),
                    _number(item.get("hl_open_interest")), _number(item.get("hl_funding")), _number(item.get("hl_premium")),
                    item.get("multiplier"), item.get("match_confidence"), json.dumps(item, separators=(",", ":")),
                )
            )
        connection.executemany(
            """INSERT INTO extremes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
        connection.commit()
    return run_id


def update_forward_outcomes(path: str | Path, horizons: tuple[int, ...] = (1, 4, 8, 24, 72, 168)) -> int:
    inserted = 0
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(SCHEMA)
        # Most source/horizon pairs have already been labelled. Loading their
        # keys once prevents repeating a future-price query for every historical
        # extreme on every hourly run.
        existing = {
            (row[0], row[1], row[2], row[3])
            for row in connection.execute(
                "SELECT source_run_id, source_side, source_rank, horizon_hours FROM forward_outcomes"
            )
        }
        sources = connection.execute(
            """SELECT e.run_id, e.side, e.extreme_rank, e.coin, e.captured_at,
                      COALESCE(e.hl_mark_price, e.hl_mid_price)
               FROM extremes e
               WHERE COALESCE(e.hl_mark_price, e.hl_mid_price) > 0"""
        ).fetchall()
        for run_id, side, rank, coin, captured_at, source_price in sources:
            source_time = datetime.fromisoformat(captured_at)
            for horizon in horizons:
                if (run_id, side, rank, horizon) in existing:
                    continue
                target_time = source_time.timestamp() + horizon * 3600
                target_text = datetime.fromtimestamp(target_time, timezone.utc).isoformat()
                future = connection.execute(
                    """SELECT captured_at, COALESCE(hl_mark_price, hl_mid_price)
                       FROM extremes
                       WHERE coin = ? AND captured_at >= ?
                         AND COALESCE(hl_mark_price, hl_mid_price) > 0
                       ORDER BY captured_at ASC LIMIT 1""",
                    (coin, target_text),
                ).fetchone()
                if future is None:
                    continue
                observed_at, forward_price = future
                before = connection.total_changes
                connection.execute(
                    """INSERT OR IGNORE INTO forward_outcomes
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        run_id, side, rank, coin, horizon, target_text, observed_at,
                        source_price, forward_price, forward_price / source_price - 1,
                    ),
                )
                inserted += connection.total_changes - before
        connection.commit()
    return inserted


def load_latest_market_context(path: str | Path) -> dict[str, Any] | None:
    """Return the last saved context so slow daily feeds can be reused safely."""
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(SCHEMA)
        row = connection.execute(
            "SELECT raw_json FROM market_context ORDER BY run_id DESC LIMIT 1"
        ).fetchone()
    return json.loads(row[0]) if row else None


def save_market_context(path: str | Path, run_id: int, context: dict[str, Any]) -> None:
    from .market_context import context_json

    btc = context.get("btc") or {}
    sp500 = context.get("sp500") or {}
    vix = context.get("vix") or {}
    us10y = context.get("us10y") or {}
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(SCHEMA)
        connection.execute(
            """INSERT OR REPLACE INTO market_context VALUES
               (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                run_id, context["captured_at"],
                _number(btc.get("price")), _number(btc.get("return_24h")), _number(btc.get("return_7d")),
                _number(btc.get("ema50_4h")), _number(btc.get("ema200_4h")), btc.get("ema_regime"),
                _number(sp500.get("close")), _number(sp500.get("return_1d")), _number(sp500.get("return_5d")),
                _number(sp500.get("sma50")), _number(sp500.get("sma200")), sp500.get("sma_regime"),
                _number(vix.get("level")), _number(vix.get("change_1d")),
                _number(us10y.get("level")), _number(us10y.get("change_5d")), context_json(context),
            ),
        )
        connection.commit()

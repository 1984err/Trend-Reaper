from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from .data import fetch_hyperliquid_candles


CATALOG_VERSION = "directional_24h_7d_v4"
CATALOG_RANK_LIMIT = 50


SCHEMA = """
CREATE TABLE IF NOT EXISTS prospective_scenario_signals (
    id INTEGER PRIMARY KEY,
    signal_run_id INTEGER NOT NULL,
    signal_side TEXT NOT NULL,
    coin TEXT NOT NULL,
    signal_time TEXT NOT NULL,
    signal_rank INTEGER NOT NULL,
    signal_change_1h REAL,
    signal_change_24h REAL NOT NULL,
    signal_change_7d REAL,
    cg_volume REAL,
    hl_day_notional_volume REAL,
    hl_open_interest REAL,
    hl_funding REAL,
    hl_premium REAL,
    btc_return_24h REAL,
    btc_return_7d REAL,
    btc_ema_regime TEXT,
    catalog_version TEXT NOT NULL DEFAULT 'baseline_v1',
    bars_json TEXT,
    matured_at TEXT,
    UNIQUE(signal_run_id, signal_side, coin)
);
CREATE INDEX IF NOT EXISTS idx_prospective_scenarios_maturity
ON prospective_scenario_signals(matured_at, signal_time);
"""


def sync_prospective_scenarios(
    database: str | Path,
    *, current_run_id: int | None = None,
    max_enrich: int | None = 12,
    ranked_signals: list[dict] | None = None,
) -> dict[str, int]:
    """Register sign-correct daily winners/losers and mature their OHLC paths."""
    inserted = enriched = failed = 0
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(SCHEMA)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(prospective_scenario_signals)")}
        if "catalog_version" not in columns:
            connection.execute("ALTER TABLE prospective_scenario_signals ADD COLUMN catalog_version TEXT NOT NULL DEFAULT 'baseline_v1'")
        if current_run_id is None:
            run_row = connection.execute("SELECT MAX(id) FROM snapshot_runs").fetchone()
            current_run_id = run_row[0] if run_row else None
        if current_run_id is None:
            connection.commit()
            return {"inserted": 0, "enriched": 0, "failed": 0}
        captured_row = connection.execute("SELECT captured_at FROM snapshot_runs WHERE id=?", (current_run_id,)).fetchone()
        if not captured_row:
            connection.commit()
            return {"inserted": 0, "enriched": 0, "failed": 0}
        now = datetime.fromisoformat(captured_row[0])
        duplicate_cutoff = (now - timedelta(hours=24)).isoformat()
        before = connection.total_changes
        if ranked_signals is None:
            connection.execute(
            """INSERT OR IGNORE INTO prospective_scenario_signals
               (signal_run_id,signal_side,coin,signal_time,signal_rank,
                signal_change_1h,signal_change_24h,signal_change_7d,cg_volume,
                hl_day_notional_volume,hl_open_interest,hl_funding,hl_premium,
                btc_return_24h,btc_return_7d,btc_ema_regime,catalog_version)
               SELECT e.run_id,e.side,e.coin,s.captured_at,e.extreme_rank,
                      e.change_1h,e.change_24h,e.change_7d,e.total_volume,
                      e.hl_day_notional_volume,e.hl_open_interest,e.hl_funding,e.hl_premium,
                      m.btc_return_24h,m.btc_return_7d,m.btc_ema_regime,?
               FROM extremes e
               JOIN snapshot_runs s ON s.id=e.run_id
               LEFT JOIN market_context m ON m.run_id=e.run_id
               WHERE e.run_id=? AND e.extreme_rank<=?
                 AND NOT EXISTS (
                   SELECT 1 FROM prospective_scenario_signals prior
                   WHERE prior.coin=e.coin AND prior.signal_side=e.side
                     AND prior.signal_time>=?
                 )""",
                (CATALOG_VERSION, current_run_id, CATALOG_RANK_LIMIT, duplicate_cutoff),
            )
        else:
            context = connection.execute("SELECT btc_return_24h,btc_return_7d,btc_ema_regime FROM market_context WHERE run_id=?", (current_run_id,)).fetchone() or (None, None, None)
            for item in ranked_signals:
                encoded_side = f"{item['side']}_{item['signal_window']}"
                if connection.execute(
                    "SELECT 1 FROM prospective_scenario_signals WHERE coin=? AND signal_side=? AND signal_time>=? LIMIT 1",
                    (item["coin"], encoded_side, duplicate_cutoff),
                ).fetchone():
                    continue
                connection.execute(
                    """INSERT OR IGNORE INTO prospective_scenario_signals
                       (signal_run_id,signal_side,coin,signal_time,signal_rank,signal_change_1h,
                        signal_change_24h,signal_change_7d,cg_volume,hl_day_notional_volume,
                        hl_open_interest,hl_funding,hl_premium,btc_return_24h,btc_return_7d,
                        btc_ema_regime,catalog_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (current_run_id, encoded_side, item["coin"], now.isoformat(), item["extreme_rank"],
                     item.get("change_1h"), item.get("change_24h"), item.get("change_7d"),
                     item.get("total_volume"), item.get("hl_day_notional_volume"), item.get("hl_open_interest"),
                     item.get("hl_funding"), item.get("hl_premium"), context[0], context[1], context[2], CATALOG_VERSION),
                )
        inserted = connection.total_changes - before
        query = """SELECT id,coin,signal_time FROM prospective_scenario_signals
                   WHERE matured_at IS NULL AND signal_time<=?
                   ORDER BY (bars_json IS NULL) DESC,signal_time DESC"""
        # Update live paths after the first complete hourly candle. Target and
        # stop outcomes can therefore resolve early; 72h is only a censoring cap.
        cutoff = (now - timedelta(hours=1)).isoformat()
        rows = connection.execute(query, (cutoff,)).fetchall()
        grouped: dict[tuple[str, str], list[int]] = {}
        for signal_id, coin, signal_time_text in rows:
            grouped.setdefault((coin, signal_time_text), []).append(signal_id)
        candidates = list(grouped.items())
        if max_enrich is not None:
            candidates = candidates[:max_enrich]
        for (coin, signal_time_text), signal_ids in candidates:
            signal_time = datetime.fromisoformat(signal_time_text)
            try:
                frame = fetch_hyperliquid_candles(
                    coin, "1h", int(signal_time.timestamp() * 1000),
                    int(min(now, signal_time + timedelta(hours=74)).timestamp() * 1000),
                )
                frame = frame.loc[frame.index > signal_time].head(72)
                if frame.empty:
                    failed += 1
                    continue
                bars = [[index.isoformat(), float(row.open), float(row.high), float(row.low), float(row.close)]
                        for index, row in frame.iterrows()]
                packed = json.dumps(bars, separators=(",", ":"))
                matured = now.isoformat() if len(frame) >= 72 else None
                connection.executemany(
                    "UPDATE prospective_scenario_signals SET bars_json=?,matured_at=? WHERE id=?",
                    [(packed, matured, signal_id) for signal_id in signal_ids],
                )
                enriched += len(signal_ids)
            except Exception:
                failed += 1
        connection.execute("PRAGMA optimize")
        connection.commit()
    return {"inserted": inserted, "enriched": enriched, "failed": failed}

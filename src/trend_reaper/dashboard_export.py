from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from .paper_simulator import PAPER_SCHEMA
from .snapshot_store import SCHEMA


def _rows(cursor: sqlite3.Cursor) -> list[dict]:
    columns = [item[0] for item in cursor.description]
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def export_dashboard(database: str | Path, output: str | Path) -> dict:
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(SCHEMA)
        connection.executescript(PAPER_SCHEMA)
        latest = connection.execute(
            """SELECT id, captured_at, coingecko_count, hyperliquid_count, matched_count
               FROM snapshot_runs WHERE matched_count>0 ORDER BY id DESC LIMIT 1"""
        ).fetchone()
        if latest is None:
            payload = {"generatedAt": datetime.now(timezone.utc).isoformat(), "status": "waiting", "latest": None}
        else:
            run_id, captured_at, cg_count, hl_count, matched_count = latest
            counts = connection.execute(
                """SELECT
                   (SELECT COUNT(*) FROM snapshot_runs WHERE matched_count>0),
                   (SELECT COUNT(*) FROM forward_outcomes),
                   (SELECT COUNT(*) FROM paper_trades WHERE status='pending'),
                   (SELECT COUNT(*) FROM paper_trades WHERE status='open'),
                   (SELECT COUNT(*) FROM paper_trades WHERE status='closed')"""
            ).fetchone()
            extremes_query = """SELECT coin, symbol, extreme_rank, change_1h, change_24h, change_7d,
                                 hl_mark_price AS mark_price, hl_day_notional_volume AS day_volume,
                                 hl_open_interest AS open_interest, hl_funding AS funding
                          FROM extremes WHERE run_id=? AND side=? ORDER BY extreme_rank LIMIT 10"""
            outcomes = _rows(
                connection.execute(
                    """SELECT e.side, o.horizon_hours, COUNT(*) AS samples,
                              AVG(o.forward_return) AS average_return,
                              AVG(CASE WHEN o.forward_return>0 THEN 1.0 ELSE 0.0 END) AS positive_rate
                       FROM forward_outcomes o
                       JOIN extremes e ON e.run_id=o.source_run_id AND e.side=o.source_side
                                      AND e.extreme_rank=o.source_rank
                       GROUP BY e.side,o.horizon_hours ORDER BY e.side,o.horizon_hours"""
                )
            )
            simulation = _rows(
                connection.execute(
                    """SELECT strategy, COUNT(*) AS trades,
                              SUM(CASE WHEN pnl>0 THEN 1 ELSE 0 END) AS wins,
                              SUM(pnl) AS net_pnl, AVG(return_pct) AS average_return
                       FROM paper_trades WHERE status='closed' GROUP BY strategy"""
                )
            )
            recent_trades = _rows(
                connection.execute(
                    """SELECT strategy,coin,status,signal_time,signal_rank,signal_change_24h,
                              entry_price,stop_price,target_price,exit_price,exit_reason,pnl
                       FROM paper_trades ORDER BY id DESC LIMIT 12"""
                )
            )
            market_context = connection.execute(
                """SELECT btc_price,btc_return_24h,btc_return_7d,btc_ema50_4h,btc_ema200_4h,btc_ema_regime,
                          sp500_close,sp500_return_1d,sp500_return_5d,sp500_sma50,sp500_sma200,sp500_sma_regime,
                          vix_level,vix_change_1d,us10y_level,us10y_change_5d,raw_json
                   FROM market_context WHERE run_id=?""",
                (run_id,),
            ).fetchone()
            payload = {
                "generatedAt": datetime.now(timezone.utc).isoformat(),
                "status": "collecting",
                "latest": {
                    "runId": run_id,
                    "capturedAt": captured_at,
                    "coingeckoMarkets": cg_count,
                    "hyperliquidMarkets": hl_count,
                    "matchedMarkets": matched_count,
                    "validSnapshots": counts[0],
                    "labelledOutcomes": counts[1],
                    "pendingTrades": counts[2],
                    "openTrades": counts[3],
                    "closedTrades": counts[4],
                },
                "losers": _rows(connection.execute(extremes_query, (run_id, "loser"))),
                "winners": _rows(connection.execute(extremes_query, (run_id, "winner"))),
                "outcomes": outcomes,
                "simulation": simulation,
                "recentTrades": recent_trades,
                "marketContext": json.loads(market_context[-1]) if market_context else None,
            }
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload

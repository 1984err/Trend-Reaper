from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from .paper_simulator import PAPER_SCHEMA
from .snapshot_store import SCHEMA
from .evaluation import evaluate_hypotheses
from .retrospective import DATASET as RETROSPECTIVE_DATASET, RETROSPECTIVE_SCHEMA, RULE_VERSION as RETROSPECTIVE_RULE_VERSION
from .prospective_scenarios import SCHEMA as PROSPECTIVE_SCENARIO_SCHEMA
from .learning_engine import SCHEMA as LEARNING_SCHEMA, latest_learning_report
from .pattern_funnel import build_pattern_funnel


def _rows(cursor: sqlite3.Cursor) -> list[dict]:
    columns = [item[0] for item in cursor.description]
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def export_dashboard(database: str | Path, output: str | Path) -> dict:
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(SCHEMA)
        connection.executescript(PAPER_SCHEMA)
        connection.executescript(RETROSPECTIVE_SCHEMA)
        connection.executescript(PROSPECTIVE_SCENARIO_SCHEMA)
        connection.executescript(LEARNING_SCHEMA)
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
            seven_day_query = """SELECT coin,symbol,ROW_NUMBER() OVER (ORDER BY change_7d {order}) AS extreme_rank,change_1h,change_24h,change_7d,
                                  hl_mark_price AS mark_price,hl_day_notional_volume AS day_volume,
                                  hl_open_interest AS open_interest,hl_funding AS funding
                           FROM extremes WHERE run_id=? AND change_7d IS NOT NULL AND change_7d {comparison} 0
                           GROUP BY coin ORDER BY change_7d {order} LIMIT 10"""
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
            paper_trades = _rows(
                connection.execute(
                    """SELECT p.id,p.strategy,p.signal_side,p.coin,p.status,p.direction,
                              p.signal_time,p.signal_rank,p.signal_change_24h,
                              p.entry_time,p.entry_price,p.stop_price,p.target_price,
                              p.exit_time,p.exit_price,p.exit_reason,p.notional,p.pnl,p.return_pct,
                              e.change_1h AS signal_change_1h,e.change_7d AS signal_change_7d,
                              e.market_cap_rank,e.total_volume,e.hl_day_notional_volume,
                              e.hl_open_interest,e.hl_funding,e.hl_premium,
                              m.btc_price,m.btc_return_24h,m.btc_return_7d,m.btc_ema_regime,
                              m.sp500_return_1d,m.sp500_return_5d,m.sp500_sma_regime,
                              m.vix_level,m.vix_change_1d,m.us10y_level,m.us10y_change_5d
                       FROM paper_trades p
                       LEFT JOIN extremes e ON e.run_id=p.signal_run_id
                                             AND e.side=p.signal_side
                                             AND e.extreme_rank=p.signal_rank
                       LEFT JOIN market_context m ON m.run_id=p.entry_run_id
                       ORDER BY p.id DESC"""
                )
            )
            retrospective_trades = _rows(
                connection.execute(
                    """SELECT id,strategy,signal_side,coin,'closed' AS status,direction,
                              signal_time,signal_rank,signal_change_1h,signal_change_24h,
                              signal_change_7d,cg_volume AS total_volume,
                              hl_day_notional_volume,btc_ema_regime,entry_time,entry_price,
                              stop_price,target_price,exit_time,exit_price,exit_reason,
                              notional,pnl,return_pct,dataset,rule_version,ambiguous_bar
                       FROM retrospective_trades WHERE dataset=? AND rule_version=? ORDER BY id DESC LIMIT 5000""",
                    (RETROSPECTIVE_DATASET, RETROSPECTIVE_RULE_VERSION),
                )
            )
            scenario_signals = _rows(
                connection.execute(
                    """SELECT ('backfill:'||id) AS id,'backfill' AS source,
                              CASE WHEN signal_side LIKE 'winner_%' THEN 'winner' ELSE 'loser' END AS signal_side,
                              CASE WHEN signal_side LIKE '%_7d' THEN '7d' ELSE '24h' END AS signal_window,
                              coin,signal_time,signal_rank,signal_change_1h,
                              signal_change_24h,signal_change_7d,cg_volume,
                              hl_day_notional_volume,bars_json
                       FROM retrospective_signals WHERE dataset=? AND rule_version=? ORDER BY signal_time""",
                    (RETROSPECTIVE_DATASET, RETROSPECTIVE_RULE_VERSION),
                )
            )
            prospective_signals = _rows(
                connection.execute(
                    """SELECT ('prospective:'||id) AS id,'prospective' AS source,
                              CASE WHEN signal_side LIKE 'winner_%' THEN 'winner' WHEN signal_side LIKE 'loser_%' THEN 'loser' ELSE signal_side END AS signal_side,
                              CASE WHEN signal_side LIKE '%_7d' THEN '7d' ELSE '24h' END AS signal_window,
                              coin,signal_time,signal_rank,signal_change_1h,
                              signal_change_24h,signal_change_7d,cg_volume,
                              hl_day_notional_volume,hl_open_interest,hl_funding,hl_premium,
                              btc_return_24h,btc_return_7d,btc_ema_regime,bars_json
                       FROM prospective_scenario_signals
                       ORDER BY signal_time"""
                )
            )
            scenario_status_row = connection.execute(
                """SELECT COUNT(*),SUM(CASE WHEN matured_at IS NOT NULL THEN 1 ELSE 0 END),
                          SUM(CASE WHEN matured_at IS NULL THEN 1 ELSE 0 END),MAX(signal_time)
                   FROM prospective_scenario_signals"""
            ).fetchone()
            scenario_signals.extend(prospective_signals)
            scenario_signals.sort(key=lambda item: item["signal_time"])
            for signal in scenario_signals:
                # The simulator needs OHLC order, not a repeated timestamp on
                # every bar. Compact paths keep the broad catalog responsive.
                raw_bars = signal.pop("bars_json")
                signal["bars"] = ([[round(float(row[1]), 10), round(float(row[2]), 10), round(float(row[3]), 10), round(float(row[4]), 10)] for row in json.loads(raw_bars)] if raw_bars else [])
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
                "losers7d": _rows(connection.execute(seven_day_query.format(comparison="<", order="ASC"), (run_id,))),
                "winners7d": _rows(connection.execute(seven_day_query.format(comparison=">", order="DESC"), (run_id,))),
                "outcomes": outcomes,
                "simulation": simulation,
                "recentTrades": recent_trades,
                "paperTrades": paper_trades,
                "evaluations": evaluate_hypotheses(paper_trades),
                "retrospectiveTrades": retrospective_trades,
                "retrospectiveEvaluations": evaluate_hypotheses(retrospective_trades),
                "scenarioCatalog": {
                    "signals": len(scenario_signals),
                    "maxRank": max((item["signal_rank"] for item in scenario_signals), default=0),
                    "minimumAbsoluteMove": min((abs(item["signal_change_24h"]) for item in scenario_signals), default=None),
                    "version": "directional_24h_7d_v4",
                },
                "prospectiveScenarioStatus": {
                    "registered": scenario_status_row[0] or 0,
                    "matured": scenario_status_row[1] or 0,
                    "pending": scenario_status_row[2] or 0,
                    "latestSignalTime": scenario_status_row[3],
                },
                "marketContext": json.loads(market_context[-1]) if market_context else None,
                "learning": latest_learning_report(database),
                "patternFunnel": build_pattern_funnel(scenario_signals),
            }
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    scenario_path = output_path.with_name("scenarios.json")
    scenario_path.write_text(json.dumps({"generatedAt": payload["generatedAt"], "signals": scenario_signals}, separators=(",", ":")), encoding="utf-8")
    return payload

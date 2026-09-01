from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any, Callable

from .notifications import send_telegram, telegram_settings
from .settings import load_local_env


SCHEMA = """
CREATE TABLE IF NOT EXISTS primary_structure_alert_state(
 id INTEGER PRIMARY KEY CHECK(id=1),
 confirmed_structure TEXT NOT NULL,
 last_run_id INTEGER NOT NULL,
 updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS primary_structure_alert_events(
 id INTEGER PRIMARY KEY,
 run_id INTEGER NOT NULL UNIQUE,
 observed_at TEXT NOT NULL,
 prior_structure TEXT NOT NULL,
 new_structure TEXT NOT NULL,
 detail_structure TEXT NOT NULL,
 confirmation_runs INTEGER NOT NULL,
 sent INTEGER NOT NULL CHECK(sent IN (0,1))
);
"""


def process_primary_structure_alert(
    database: str | Path,
    *,
    run_id: int,
    observed_at: str,
    market_state: dict[str, Any],
    sender: Callable[[str], bool] | None = None,
    configured: bool | None = None,
) -> dict[str, Any]:
    """Alert once when the dashboard's exact Primary Structure value changes."""
    load_local_env()
    enabled = os.getenv("TELEGRAM_STRUCTURE_ALERTS", "true").strip().lower() not in {"0", "false", "no"}
    if configured is None:
        configured = telegram_settings() is not None
    current = str(market_state.get("structure") or "unknown")
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    try:
        connection.executescript(SCHEMA)
        row = connection.execute("SELECT * FROM primary_structure_alert_state WHERE id=1").fetchone()
        if row is None:
            connection.execute(
                "INSERT INTO primary_structure_alert_state(id,confirmed_structure,last_run_id,updated_at) VALUES(1,?,?,?)",
                (current, run_id, observed_at),
            )
            connection.commit()
            return {"status": "baseline_initialized", "structure": current, "sent": False}
        if run_id <= int(row["last_run_id"]):
            return {"status": "already_processed", "structure": current, "sent": False}
        confirmed = str(row["confirmed_structure"])
        if current == confirmed:
            connection.execute(
                "UPDATE primary_structure_alert_state SET last_run_id=?,updated_at=? WHERE id=1",
                (run_id, observed_at),
            )
            connection.commit()
            return {"status": "unchanged", "structure": current, "sent": False}
        message = "\n".join(
            [
                "TREND REAPER — PRIMARY STRUCTURE CHANGED",
                f"{confirmed.replace('_', ' ').title()} → {current.replace('_', ' ').title()}",
                f"7d positive breadth: {float(market_state.get('breadth7d') or 0):.1f}%",
                f"7d six-hour slope: {float((market_state.get('slopes') or {}).get('breadth7d') or 0):+.1f} percentage points",
                "Research context only — not a trade signal.",
            ]
        )
        did_send = bool(enabled and configured and (sender or send_telegram)(message))
        connection.execute(
            "INSERT INTO primary_structure_alert_events(run_id,observed_at,prior_structure,new_structure,detail_structure,confirmation_runs,sent) VALUES(?,?,?,?,?,?,?)",
            (run_id, observed_at, confirmed, current, current, 1, int(did_send)),
        )
        if did_send:
            connection.execute(
                "UPDATE primary_structure_alert_state SET confirmed_structure=?,last_run_id=?,updated_at=? WHERE id=1",
                (current, run_id, observed_at),
            )
        connection.commit()
        return {
            "status": "alert_sent" if did_send else "alert_ready_not_sent",
            "prior": confirmed,
            "structure": current,
            "configured": configured,
            "enabled": enabled,
            "sent": did_send,
        }
    finally:
        connection.close()

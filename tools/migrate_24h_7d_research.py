from __future__ import annotations

import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trend_reaper.prospective_scenarios import CATALOG_VERSION, SCHEMA


DATABASE = Path("data/collector/extremes.db")


def migrate(database: Path = DATABASE) -> dict[str, int | str]:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = database.with_name(f"{database.stem}.before-24h-7d-{stamp}{database.suffix}")
    shutil.copy2(database, backup)
    inserted = 0
    with sqlite3.connect(database) as connection:
        connection.executescript(SCHEMA)
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("UPDATE prospective_scenario_signals SET signal_side=signal_side||'_24h' WHERE signal_side IN ('winner','loser')")
        connection.execute("UPDATE prospective_scenario_signals SET catalog_version=?", (CATALOG_VERSION,))
        connection.execute("DELETE FROM prospective_scenario_signals WHERE signal_side IN ('winner_7d','loser_7d')")
        run_ids = [row[0] for row in connection.execute("SELECT id FROM snapshot_runs ORDER BY id")]
        last_seen: dict[tuple[str, str], datetime] = {}
        for run_id in run_ids:
            rows = [dict(zip(("coin","signal_time","change_1h","change_24h","change_7d","cg_volume","hl_volume","oi","funding","premium"), row)) for row in connection.execute(
                """SELECT coin,captured_at,change_1h,change_24h,change_7d,total_volume,
                          hl_day_notional_volume,hl_open_interest,hl_funding,hl_premium
                   FROM extremes WHERE run_id=? GROUP BY coin""", (run_id,)
            )]
            known = [row for row in rows if row["change_7d"] is not None and float(row["change_7d"]) != 0]
            for side, ranked in (
                ("loser_7d", sorted((r for r in known if float(r["change_7d"]) < 0), key=lambda r: r["change_7d"])[:50]),
                ("winner_7d", sorted((r for r in known if float(r["change_7d"]) > 0), key=lambda r: r["change_7d"], reverse=True)[:50]),
            ):
                for rank, row in enumerate(ranked, 1):
                    signal_time = datetime.fromisoformat(row["signal_time"])
                    key = (row["coin"], side)
                    if key in last_seen and signal_time < last_seen[key] + timedelta(hours=24):
                        continue
                    last_seen[key] = signal_time
                    source = connection.execute(
                        """SELECT bars_json,matured_at,btc_return_24h,btc_return_7d,btc_ema_regime
                           FROM prospective_scenario_signals WHERE signal_run_id=? AND coin=? LIMIT 1""",
                        (run_id, row["coin"]),
                    ).fetchone() or (None, None, None, None, None)
                    before = connection.total_changes
                    connection.execute(
                        """INSERT OR IGNORE INTO prospective_scenario_signals
                           (signal_run_id,signal_side,coin,signal_time,signal_rank,signal_change_1h,
                            signal_change_24h,signal_change_7d,cg_volume,hl_day_notional_volume,
                            hl_open_interest,hl_funding,hl_premium,btc_return_24h,btc_return_7d,
                            btc_ema_regime,catalog_version,bars_json,matured_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (run_id, side, row["coin"], row["signal_time"], rank, row["change_1h"],
                         row["change_24h"], row["change_7d"], row["cg_volume"], row["hl_volume"],
                         row["oi"], row["funding"], row["premium"], source[2], source[3], source[4],
                         CATALOG_VERSION, source[0], source[1]),
                    )
                    inserted += connection.total_changes - before
        connection.execute("DELETE FROM learning_runs")
        connection.execute("DELETE FROM strategy_registry")
        connection.execute("PRAGMA optimize")
        connection.commit()
    return {"backup": str(backup), "seven_day_prospective_inserted": inserted}


if __name__ == "__main__":
    print(migrate())

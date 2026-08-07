import sqlite3
from contextlib import closing

from trend_reaper.dashboard_export import export_dashboard
from trend_reaper.market_context import collect_market_context
from trend_reaper.snapshot_store import SCHEMA, save_market_context


database = "data/collector/extremes.db"
with closing(sqlite3.connect(database)) as connection:
    connection.executescript(SCHEMA)
    row = connection.execute("SELECT id FROM snapshot_runs ORDER BY id DESC LIMIT 1").fetchone()
if row is None:
    raise RuntimeError("No snapshot exists to attach context to.")

context = collect_market_context()
save_market_context(database, int(row[0]), context)
export_dashboard(database, "dashboard/public/data/dashboard.json")
print({"run_id": int(row[0]), "context": context})

from __future__ import annotations

import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from trend_reaper.dashboard_export import export_dashboard
from trend_reaper.retrospective import RULE_VERSION
from trend_reaper.prospective_scenarios import CATALOG_VERSION


DATABASE = Path("data/collector/extremes.db")
FAST_DATABASE = Path("data/fast-monitor/fast_alerts.db")


def invalid(side: str, column: str = "change_24h") -> str:
    return f"(({side}='loser' AND {column}>=0) OR ({side}='winner' AND {column}<=0))"


def repair(database: Path = DATABASE) -> dict[str, int | str]:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = database.with_name(f"{database.stem}.before-directional-fix-{stamp}{database.suffix}")
    shutil.copy2(database, backup)
    counts: dict[str, int | str] = {"backup": str(backup)}
    with sqlite3.connect(database) as connection:
        connection.execute("BEGIN IMMEDIATE")
        operations = (
            ("extremes", f"DELETE FROM extremes WHERE {invalid('side')}") ,
            ("forward_outcomes", "DELETE FROM forward_outcomes WHERE NOT EXISTS (SELECT 1 FROM extremes e WHERE e.run_id=forward_outcomes.source_run_id AND e.side=forward_outcomes.source_side AND e.extreme_rank=forward_outcomes.source_rank)"),
            ("prospective_scenario_signals", f"DELETE FROM prospective_scenario_signals WHERE {invalid('signal_side', 'signal_change_24h')}"),
            ("retrospective_signals", f"DELETE FROM retrospective_signals WHERE {invalid('signal_side', 'signal_change_24h')}"),
            ("retrospective_trades", f"DELETE FROM retrospective_trades WHERE {invalid('signal_side', 'signal_change_24h')}"),
        )
        for name, sql in operations:
            before = connection.total_changes
            connection.execute(sql)
            counts[name] = connection.total_changes - before
        connection.execute("UPDATE prospective_scenario_signals SET catalog_version=?", (CATALOG_VERSION,))
        connection.execute("UPDATE retrospective_signals SET rule_version=?", (RULE_VERSION,))
        connection.execute("UPDATE retrospective_trades SET rule_version=?", (RULE_VERSION,))
        connection.execute("DELETE FROM learning_runs")
        connection.execute("DELETE FROM strategy_registry")
        connection.execute("PRAGMA optimize")
        connection.commit()
    if FAST_DATABASE.exists():
        with sqlite3.connect(FAST_DATABASE) as connection:
            connection.execute("DELETE FROM fast_setup_alerts")
            connection.commit()
    export_dashboard(database, "dashboard/public/data/dashboard.json")
    return counts


if __name__ == "__main__":
    print(repair())

from __future__ import annotations

import json

from trend_reaper.extreme_turning_points import backfill_extreme_pre_exit_paths, extreme_research_summary


def main() -> None:
    database = "data/collector/extremes.db"
    migration = backfill_extreme_pre_exit_paths(database)
    summary = extreme_research_summary(database)["preExitPaths"]
    print(json.dumps({"migration": migration, "audit": summary}, indent=2))


if __name__ == "__main__":
    main()

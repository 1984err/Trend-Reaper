import json

from trend_reaper.extreme_turning_points import (
    backfill_extreme_audit_infrastructure,
    extreme_research_summary,
)


DATABASE = "data/collector/extremes.db"


if __name__ == "__main__":
    migration = backfill_extreme_audit_infrastructure(DATABASE)
    audit = extreme_research_summary(DATABASE).get("ledgerAudit") or {}
    print(json.dumps({"migration": migration, "audit": audit}, indent=2, allow_nan=False))

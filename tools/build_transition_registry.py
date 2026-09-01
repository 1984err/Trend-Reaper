import json

from trend_reaper.token_transition_registry import backfill_transition_registry, transition_registry_summary


DATABASE = "data/collector/extremes.db"

print(json.dumps(backfill_transition_registry(DATABASE), indent=2))
print(json.dumps(transition_registry_summary(DATABASE), indent=2))

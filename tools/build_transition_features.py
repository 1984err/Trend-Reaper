import json

from trend_reaper.transition_features import backfill_transition_features, transition_feature_summary


DATABASE = "data/collector/extremes.db"

print(json.dumps(backfill_transition_features(DATABASE), indent=2))
print(json.dumps(transition_feature_summary(DATABASE, full_integrity=True), indent=2))

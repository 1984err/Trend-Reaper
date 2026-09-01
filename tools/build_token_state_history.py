from __future__ import annotations

import json

from trend_reaper.token_state_history import backfill_token_state_history, token_state_history_summary


DATABASE = "data/collector/extremes.db"

print(json.dumps(backfill_token_state_history(DATABASE), indent=2))
print(json.dumps(token_state_history_summary(DATABASE), indent=2))

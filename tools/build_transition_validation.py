from __future__ import annotations

import json

from trend_reaper.transition_validation import install_or_refresh_transition_validation, transition_validation_summary


print(json.dumps(install_or_refresh_transition_validation("data/collector/extremes.db"), indent=2))
print(json.dumps(transition_validation_summary("data/collector/extremes.db"), indent=2))

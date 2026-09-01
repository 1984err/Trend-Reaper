from __future__ import annotations

import json

from trend_reaper.transition_discovery import build_transition_discovery, transition_discovery_summary


print(json.dumps(build_transition_discovery("data/collector/extremes.db"), indent=2))
print(json.dumps(transition_discovery_summary("data/collector/extremes.db"), indent=2))

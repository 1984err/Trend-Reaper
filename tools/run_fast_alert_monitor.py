import json

from trend_reaper.fast_monitor import run_fast_monitor


print(json.dumps(run_fast_monitor(), indent=2))

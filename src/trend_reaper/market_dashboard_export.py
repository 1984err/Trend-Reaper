from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .major_trend import build_major_trend
from .research_memory import refresh_outcomes


def export_market_dashboard(database: str | Path, output: str | Path, project_root: str | Path = ".") -> dict:
    trend=build_major_trend(database, project_root)
    refresh_outcomes(database,trend)
    payload = {
        "schemaVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "majorTrend": trend,
    }
    destination = Path(output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, indent=2, allow_nan=False), encoding="utf-8")
    os.replace(temporary, destination)
    return payload

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


CANDIDATES_PATH = Path("data/frozen-candidates.json")


def load_candidates(path: Path = CANDIDATES_PATH) -> list[dict]:
    if not path.exists():
        return []
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return value if isinstance(value, list) else []


def validate_candidates(value: object) -> list[dict]:
    if not isinstance(value, list) or len(value) > 100:
        raise ValueError("invalid_candidates")
    required = {"id", "name", "strategy", "signalSide", "direction", "filters", "thresholds", "tradePlan", "frozenAt"}
    seen: set[str] = set()
    for candidate in value:
        if not isinstance(candidate, dict) or not required.issubset(candidate):
            raise ValueError("invalid_candidate")
        candidate_id = candidate.get("id")
        if not isinstance(candidate_id, str) or not candidate_id or len(candidate_id) > 100 or candidate_id in seen:
            raise ValueError("invalid_candidate_id")
        if candidate.get("signalSide") not in {"winner", "loser"} or candidate.get("direction") not in {-1, 1}:
            raise ValueError("invalid_candidate_direction")
        if not isinstance(candidate.get("filters"), dict) or not isinstance(candidate.get("thresholds"), dict) or not isinstance(candidate.get("tradePlan"), dict):
            raise ValueError("invalid_candidate_rules")
        seen.add(candidate_id)
    return value


def save_candidates(value: object, path: Path = CANDIDATES_PATH) -> int:
    candidates = validate_candidates(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix="frozen-candidates-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(candidates, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return len(candidates)

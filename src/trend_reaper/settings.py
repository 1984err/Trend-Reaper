from __future__ import annotations

import os
from pathlib import Path


def load_local_env(path: str | Path = ".env.local") -> dict[str, str]:
    loaded: dict[str, str] = {}
    env_path = Path(path)
    if not env_path.exists():
        return loaded
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value
        loaded[key] = value
    return loaded


def require_coingecko_key() -> str:
    load_local_env()
    key = os.getenv("COINGECKO_API_KEY", "").strip()
    if not key:
        raise RuntimeError("COINGECKO_API_KEY is missing. Add it to .env.local.")
    return key


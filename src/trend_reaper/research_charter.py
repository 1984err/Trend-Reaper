from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any


def load_research_charter(project_root: str | Path) -> dict[str, Any]:
    path = Path(project_root) / "docs" / "research_charter.md"
    text = path.read_text(encoding="utf-8")
    version_match = re.search(r"^version:\s*([^\s]+)\s*$", text, re.MULTILINE)
    primer_match = re.search(
        r"^## Hermes compact primer\s*$\r?\n(.*)\Z",
        text,
        re.MULTILINE | re.DOTALL,
    )
    if not version_match or not primer_match:
        raise RuntimeError("Research Charter is missing its version or compact primer.")
    compact = " ".join(
        line.strip() for line in primer_match.group(1).splitlines() if line.strip()
    )
    return {
        "version": version_match.group(1),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "compactPrimer": compact,
        "path": "docs/research_charter.md",
    }

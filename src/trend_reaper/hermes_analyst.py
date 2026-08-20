from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


REPORT_SCHEMA_VERSION = 1


def build_evidence_packet(dashboard_path: str | Path) -> dict[str, Any]:
    """Build a deliberately small, read-only packet for the analyst."""
    payload = json.loads(Path(dashboard_path).read_text(encoding="utf-8"))

    def compact_cohort(value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        keys = ("trades", "uniqueCoins", "winRate", "averageReturn", "profitFactor", "netPnl", "maxDrawdown")
        return {key: value.get(key) for key in keys if key in value}

    def compact_pattern(value: dict[str, Any]) -> dict[str, Any]:
        return {
            "key": value.get("key"),
            "label": value.get("label"),
            "discovery": compact_cohort(value.get("discovery")),
            "validation": compact_cohort(value.get("validation")),
            "averageReturnLift": value.get("averageReturnLift"),
        }

    def compact_feature(value: dict[str, Any]) -> dict[str, Any]:
        keys = ("key", "label", "winnerMedian", "loserMedian", "winnerAverage", "loserAverage", "winnerCoverage", "loserCoverage")
        return {key: value.get(key) for key in keys if key in value}

    def compact_stability(value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        return {key: compact_cohort(value.get(key)) for key in ("firstHalf", "secondHalf") if key in value}

    def compact_evaluation(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "strategy": item.get("strategy"),
            "status": item.get("status"),
            "verdict": item.get("verdict"),
            "overall": compact_cohort(item.get("overall")),
            "discovery": compact_cohort(item.get("discovery")),
            "validation": compact_cohort(item.get("validation")),
            "stability": compact_stability(item.get("stability")),
            "patterns": [compact_pattern(value) for value in (item.get("patterns") or [])[:3]],
            "featureComparison": [compact_feature(value) for value in (item.get("featureComparison") or [])[:4]],
        }

    return {
        "packetSchema": REPORT_SCHEMA_VERSION,
        "dashboardGeneratedAt": payload.get("generatedAt"),
        "collectionStatus": payload.get("status"),
        "latestSnapshot": payload.get("latest"),
        "marketContext": payload.get("marketContext"),
        "currentExtremes": {
            "winners": (payload.get("winners") or [])[:10],
            "losers": (payload.get("losers") or [])[:10],
        },
        "prospectiveEvaluations": [compact_evaluation(item) for item in (payload.get("evaluations") or [])],
        "retrospectiveEvaluations": [compact_evaluation(item) for item in (payload.get("retrospectiveEvaluations") or [])],
        "learning": payload.get("learning"),
    }


def _hermes_executable() -> Path:
    override = os.environ.get("HERMES_EXECUTABLE")
    if override:
        return Path(override)
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        raise RuntimeError("LOCALAPPDATA is unavailable; Hermes could not be located.")
    return Path(local_app_data) / "hermes" / "hermes-agent" / "venv" / "Scripts" / "hermes.exe"


def _extract_report(output: str) -> str:
    clean = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", output)
    match = re.search(r"<trend_reaper_report>\s*(.*?)\s*</trend_reaper_report>", clean, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    # Quiet mode should emit only the answer plus session metadata. Preserve a
    # useful response if a model omits the requested wrapper.
    return re.split(r"\nSession:\s*", clean, maxsplit=1)[0].strip()


def run_hermes_analysis(project_root: str | Path, *, timeout_seconds: int = 180) -> dict[str, Any]:
    root = Path(project_root).resolve()
    dashboard_path = root / "dashboard" / "public" / "data" / "dashboard.json"
    evidence = build_evidence_packet(dashboard_path)
    executable = _hermes_executable()
    if not executable.is_file():
        raise RuntimeError("Hermes is not installed at the expected location.")

    prompt = """You are the on-demand research analyst for Trend Reaper, a paper-only market research system.
Analyze only the evidence packet below. Do not use tools, browse, modify files, place trades, or invent missing facts.
Distinguish prospective evidence from retrospective reconstruction. Small samples, missing values, and model drift must be stated plainly.
Return a concise Markdown report wrapped exactly in <trend_reaper_report> tags with these headings:
## Decision summary
## Strongest evidence
## Weaknesses and conflicts
## Next controlled tests
## Current setup watchlist
The watchlist is research context, not a trade instruction. Recommend at most three pre-specified tests and explain what result would falsify each.

EVIDENCE_PACKET_JSON:
""" + json.dumps(evidence, separators=(",", ":"), allow_nan=False)

    command = [
        str(executable), "chat", "--query-file", "-", "--quiet",
        "--max-turns", "1", "--safe-mode", "--source", "tool",
        "--in", str(root),
    ]
    startup = subprocess.STARTUPINFO() if os.name == "nt" else None
    if startup:
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    completed = subprocess.run(
        command,
        input=prompt,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=timeout_seconds,
        check=False,
        startupinfo=startup,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "Hermes returned no diagnostic.").strip()
        raise RuntimeError(f"Hermes analysis failed: {detail[-500:]}")
    report = _extract_report(completed.stdout)
    if not report:
        raise RuntimeError("Hermes returned an empty report.")

    result = {
        "schemaVersion": REPORT_SCHEMA_VERSION,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "evidenceGeneratedAt": evidence.get("dashboardGeneratedAt"),
        "analyst": "Hermes",
        "mode": "manual_read_only",
        "report": report,
    }
    destination = root / "data" / "hermes-research" / "latest.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2), encoding="utf-8")
    os.replace(temporary, destination)
    return result

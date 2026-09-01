from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .research_memory import compact_memory, save_review
from .research_charter import load_research_charter


REPORT_SCHEMA_VERSION = 12


def build_evidence_packet(dashboard_path: str | Path, memory: dict[str,Any] | None = None, charter: dict[str,Any] | None = None) -> dict[str, Any]:
    """Build a deliberately small, read-only packet for the analyst."""
    payload = json.loads(Path(dashboard_path).read_text(encoding="utf-8"))

    trend = payload.get("majorTrend") or {}
    research = trend.get("research") or {}
    latest = trend.get("latest") or {}
    packet = {
        "packetSchema": REPORT_SCHEMA_VERSION,
        "dashboardGeneratedAt": payload.get("generatedAt"),
        "activeStudy": {
            **(research.get("activeTransitionResearch") or {}),
            "blockers": research.get("blockers") or [],
            "activeContract": research.get("activeContract") or {},
        },
        "collectionStatus": {
            "status": trend.get("status"),
            "latestCapturedAt": latest.get("capturedAt"),
            "universeCount": latest.get("assets"),
            "signBreadthContext": latest.get("signBreadthCounts") or {},
            "prospectiveDays": research.get("prospectiveDays"),
            "calendarSpanDays": research.get("calendarSpanDays"),
            "collectionCoverage": research.get("collectionCoverage"),
            "collectionCoverageObservedHours": research.get("collectionCoverageObservedHours"),
            "collectionCoverageExpectedHours": research.get("collectionCoverageExpectedHours"),
            "collectionCoverageDefinition": research.get("collectionCoverageDefinition"),
            "collectionGaps": research.get("collectionGaps") or [],
            "sources": trend.get("sources") or {},
            "metricIntegrity": trend.get("metricIntegrity") or {},
        },
        "legacyResearchBoundary": trend.get("legacyResearchArchive") or research.get("legacyArchive") or {},
    }
    if memory is not None:
        packet["researchMemory"] = memory
        packet["evidenceDelta"] = {"reviewReasons":memory.get("reviewReasons",[]),"previousReviewAt":(memory.get("previousReviews") or [{}])[0].get("generatedAt")}
    if charter is not None:
        packet["researchCharter"] = charter
    return packet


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


def _extract_memory(output: str) -> dict[str,Any]:
    clean = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", output)
    match = re.search(r"<trend_reaper_memory>\s*(.*?)\s*</trend_reaper_memory>", clean, re.DOTALL | re.IGNORECASE)
    if not match:
        return {"recommendations": []}
    try:
        value=json.loads(match.group(1))
        return value if isinstance(value,dict) else {"recommendations":[]}
    except json.JSONDecodeError:
        return {"recommendations": []}


def run_hermes_analysis(project_root: str | Path, *, timeout_seconds: int = 180) -> dict[str, Any]:
    root = Path(project_root).resolve()
    dashboard_path = root / "dashboard" / "public" / "data" / "dashboard.json"
    database_path=root / "data" / "collector" / "extremes.db"
    dashboard_payload=json.loads(dashboard_path.read_text(encoding="utf-8"))
    trend=dashboard_payload.get("majorTrend") or {}
    memory=compact_memory(database_path,trend)
    charter=load_research_charter(root)
    evidence = build_evidence_packet(dashboard_path,memory,charter)
    executable = _hermes_executable()
    if not executable.is_file():
        raise RuntimeError("Hermes is not installed at the expected location.")

    destination = root / "data" / "hermes-research" / "latest.json"
    if destination.exists():
        try:
            cached = json.loads(destination.read_text(encoding="utf-8"))
            if cached.get("schemaVersion") == REPORT_SCHEMA_VERSION and cached.get("charterHash") == charter["sha256"] and cached.get("evidenceGeneratedAt") == evidence.get("dashboardGeneratedAt"):
                cached["cacheHit"] = True
                return cached
        except (OSError, ValueError):
            pass

    prompt = """You are an adversarial but productive quantitative research committee reviewing Trend Reaper's active ranked-extreme turning-point study.
Treat the Research Charter and active contract in the evidence packet as governing. Audit the thesis, exact list construction, data lineage, event logic, case/control design, statistical limitations, dashboard claims, and next research build. Do not predict the market or recommend trades.

The active source population is the point-in-time CoinGecko top 300 by market capitalization after a $50,000 24-hour volume floor, with no hidden asset-class exclusions. For each separate 24h and 7d horizon, the 30 highest returns are winners, the 30 lowest are losers, and every other eligible token is middle/background.

Primary channel: a loser-origin episode begins in the bottom-30 loser list. The first observed exit from that list is a turning-point candidate. It confirms on entry into the top-30 winner list for the same horizon, relapses on earlier re-entry into the loser list, remains pending otherwise, and is censored on an outage, missing observation, or universe exit. A directly observed bottom-30 to top-30 jump is both the exit and immediate confirmation with zero observed elapsed minutes; this is a frozen thesis rule, not an implementation defect or invitation to add persistence. The winner-origin channel is symmetric and required.

The prior top-200 sign study classified every positive return as winner and every negative return as loser. Its state rows, zero crossings, feature scores, candidates, validation data, reports, and memory are archived read-only and are not evidence for this contract. Explicitly flag any active packet field that blends or revives them.

The corrected build currently stops after durable ranked membership, origin episodes, extreme-list exits, opposite-tail confirmations, relapses, and censoring. Pre-exit feature discovery and validation are not active. Do not criticize their absence as a data failure; instead audit whether the foundation is sufficient to build them cleanly. Do not promote raw attempt or snapshot counts as independent evidence.

Return concise Markdown wrapped exactly in <trend_reaper_report> tags with:
## Research health
## Contract integrity
## What is failing and why
## Archive-boundary audit
## Data and system improvements
## Next controlled tests

Recommend at most three bounded tests with exact falsifiers. Then return <trend_reaper_memory> containing strict JSON:
{"recommendations":[{"title":"short title","hypothesis":"specific claim","test":"predeclared controlled test","falsifier":"exact rejection condition","rationale":"why this is next","linkedCandidateId":null,"linkedCandidateIds":[],"minimumMatured":20,"priority":"high|medium|low"}]}
Do not repeat an open recommendation from researchMemory.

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
    structured_memory = _extract_memory(completed.stdout)
    if not report:
        raise RuntimeError("Hermes returned an empty report.")

    result = {
        "schemaVersion": REPORT_SCHEMA_VERSION,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "evidenceGeneratedAt": evidence.get("dashboardGeneratedAt"),
        "analyst": "Hermes",
        "mode": "manual_read_only",
        "charterVersion": charter["version"],
        "charterHash": charter["sha256"],
        "report": report,
    }
    saved=save_review(database_path,evidence=evidence,report=report,memory=structured_memory)
    result["memory"]={**saved,"recommendationsReturned":len(structured_memory.get("recommendations",[]))}
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2), encoding="utf-8")
    os.replace(temporary, destination)
    return result

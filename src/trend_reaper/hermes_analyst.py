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


REPORT_SCHEMA_VERSION = 4


def build_evidence_packet(dashboard_path: str | Path, memory: dict[str,Any] | None = None, charter: dict[str,Any] | None = None) -> dict[str, Any]:
    """Build a deliberately small, read-only packet for the analyst."""
    payload = json.loads(Path(dashboard_path).read_text(encoding="utf-8"))

    trend = payload.get("majorTrend") or {}
    research = trend.get("research") or {}
    packet = {
        "packetSchema": REPORT_SCHEMA_VERSION,
        "dashboardGeneratedAt": payload.get("generatedAt"),
        "currentRegime": {key: trend.get(key) for key in ("status", "latest", "velocity6h", "descriptiveCompleteness", "summary", "confirmation", "invalidation")},
        "hierarchicalMarketState": trend.get("marketState"),
        "marketContext": trend.get("marketContext"),
        "researchStatus": research,
        "regimeContracts": {
            "legacy": research.get("legacyRegimeContract"),
            "hierarchical": research.get("hierarchicalStateContract"),
        },
        "independentEpisodeTable": research.get("independentEpisodes") or [],
        "recentRegimeHistory": (trend.get("history") or [])[-72:],
        "stratifiedAssetBehavior": trend.get("assetStrata") or {},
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

    prompt = """You are an adversarial but productive quantitative research committee reviewing Trend Reaper, a read-only crypto major-trend study.
The evidence packet contains the active versioned Research Charter. Treat its compact primer as the governing mission, evidence standard, non-goals, and authority contract for this review.
Your subject is the thesis, study design, data, labels, formulas, pattern-discovery process, model claims, dashboard language, and ability to learn—not a prediction of the current market.
Analyze only the evidence packet below. Do not use tools, browse, modify files, place trades, issue directional market calls, or invent missing facts.
Distinguish prospective evidence from retrospective reconstruction. Treat adjacent snapshots as correlated observations, not independent evidence. Small samples, missing values, universe drift, source coverage, benchmark failure, threshold instability, and model drift must be stated plainly.
Look for patterns that persist across discovery, validation, holdout, neighboring thresholds, horizons, and prospective episodes. Explain conflicts instead of averaging them away.
Audit logical validity before statistical significance: ask whether each label follows from its formula, whether a descriptive condition is improperly presented as a directional forecast, whether time horizons are conflated, and whether dashboard confidence is stronger than the evidence. A 0/N claim may be too small for permanent rejection but still deserve immediate suspension from operational interpretation. Preserve the original frozen experiment while treating any revised definition as a new version.
Inspect winner/loser counts, slopes, horizon interactions, loser-to-winner migration, top-50 propagation, volume/OI confirmation, leadership, macro conditioning, episode independence, base-rate lift, and source coverage. Explicitly identify collected fields that are unused or incapable of answering the thesis.
Recommend changes when the evidence identifies a specific logical, data, measurement, horizon, regime-conditioning, model, or product-communication problem. Never move a threshold merely to rescue a failed result; redesigning a logically invalid construct is allowed only as a separately versioned prospective hypothesis.
Return a concise Markdown report wrapped exactly in <trend_reaper_report> tags with these headings:
## Research health
## Patterns worth tracking
## What is failing and why
## Thesis and label audit
## Data and system improvements
## Next controlled tests
For each pattern, state whether it is historical-only, holdout-surviving, or prospectively supported. Recommend at most three pre-specified tests, the exact question each tests, and what result would falsify it. Prefer removing weak inputs over adding complexity. This is research guidance, never a trade instruction.
After the report, return a second block wrapped exactly in <trend_reaper_memory> tags containing strict JSON with this schema:
{"recommendations":[{"title":"short title","hypothesis":"specific claim","test":"predeclared controlled test","falsifier":"exact rejection condition","rationale":"why this is the next useful test","linkedCandidateId":null,"linkedCandidateIds":[],"minimumMatured":20,"priority":"high|medium|low"}]}
Use linkedCandidateIds when one stability test must pass across multiple exact candidate IDs; otherwise use linkedCandidateId. Every ID must exactly match candidatePatterns. State the predeclared independent-episode sample in minimumMatured. Return zero to three recommendations. Do not repeat an open recommendation from researchMemory.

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

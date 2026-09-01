from __future__ import annotations

import json
from pathlib import Path
from typing import Any


ACTIVE_CONTRACT_VERSION = "extreme-turning-point-v1"
LEGACY_CONTRACT_VERSION = "legacy-pre-transition"


def load_legacy_research_archive(project_root: str | Path) -> dict[str, Any]:
    path = Path(project_root) / "docs" / "legacy_research_archive.json"
    archive = json.loads(path.read_text(encoding="utf-8"))
    if archive.get("status") != "archived_read_only":
        raise RuntimeError("Legacy research archive is not read-only.")
    if archive.get("activeContractVersion") != ACTIVE_CONTRACT_VERSION:
        raise RuntimeError("Legacy archive does not match the active research contract.")
    policy = archive.get("policy") or {}
    if any(
        (
            policy.get("computeInLiveCollector"),
            policy.get("includeInActiveDashboardInterpretation"),
            policy.get("includeInHermesEvidence"),
            policy.get("deleteSourceOrHistoricalRecords"),
        )
    ):
        raise RuntimeError("Legacy archive policy permits an unsafe active or destructive action.")
    studies = archive.get("studies") or []
    if not studies or any(not item.get("id") or not item.get("reason") for item in studies):
        raise RuntimeError("Legacy archive is missing a study identifier or archival reason.")
    return archive


def archive_summary(project_root: str | Path) -> dict[str, Any]:
    archive = load_legacy_research_archive(project_root)
    return {
        "archiveVersion": archive["archiveVersion"],
        "status": archive["status"],
        "activeContractVersion": archive["activeContractVersion"],
        "archivedAt": archive["archivedAt"],
        "studyCount": len(archive["studies"]),
        "studies": [
            {"id": item["id"], "description": item["description"], "reason": item["reason"]}
            for item in archive["studies"]
        ],
        "preservation": "Source and historical records retained; no archived result is active evidence.",
    }

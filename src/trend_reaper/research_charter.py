from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any


def load_research_charter(project_root: str | Path) -> dict[str, Any]:
    path = Path(project_root) / "docs" / "research_charter.md"
    contract_path = Path(project_root) / "docs" / "token_transition_contract.json"
    text = path.read_text(encoding="utf-8")
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    version_match = re.search(r"^version:\s*([^\s]+)\s*$", text, re.MULTILINE)
    primer_match = re.search(
        r"^## Hermes compact primer\s*$\r?\n(.*)\Z",
        text,
        re.MULTILINE | re.DOTALL,
    )
    if not version_match or not primer_match:
        raise RuntimeError("Research Charter is missing its version or compact primer.")
    if contract.get("status") != "frozen_prospective" or contract.get("contractVersion") != "extreme-turning-point-v1":
        raise RuntimeError("Turning-point contract is not the frozen active contract.")
    if set((contract.get("extremeLists") or {}).get("horizons") or []) != {"24h", "7d"}:
        raise RuntimeError("Turning-point contract must define separate 24h and 7d lists.")
    universe = contract.get("universe") or {}
    if universe.get("minimum24hVolumeUsd") != 50000 or "top 300" not in universe.get("definition", ""):
        raise RuntimeError("Turning-point universe must be the volume-qualified point-in-time top 300.")
    lists = contract.get("extremeLists") or {}
    if not str(lists.get("winners", "")).startswith("30 highest") or not str(lists.get("losers", "")).startswith("30 lowest"):
        raise RuntimeError("Turning-point contract must use fixed top/bottom-30 tails.")
    lineage = lists.get("rankLineage") or {}
    if (
        "before Trend Reaper eligibility filters" not in str(lineage.get("providerMarketCapRank", ""))
        or "after provider top-300" not in str(lineage.get("eligibleOrdinal", ""))
        or lists.get("eligibleOrdinalIsTieBreaker") is not False
        or "providerMarketCapRank ascending" not in str(lists.get("ties", ""))
    ):
        raise RuntimeError("Turning-point contract must distinguish provider rank from eligible ordinal and freeze the provider-rank tie key.")
    primary = contract.get("primaryChannel") or {}
    if primary.get("origin") != "loser" or "top-30 winner" not in primary.get("confirmedReversal", "") or "immediate confirmation" not in primary.get("directJump", "") or "dependent" not in primary.get("afterRelapse", ""):
        raise RuntimeError("Turning-point contract has the wrong primary reversal outcome.")
    maturity = contract.get("inferenceMaturity") or {}
    if (
        maturity.get("version") != "extreme-inference-maturity-v1"
        or maturity.get("marketTimeBlockHours") != 6
        or maturity.get("minimumUniqueConfirmedEpisodeClustersPerStratum") != 20
        or maturity.get("minimumUniqueRelapsedEpisodeClustersPerStratum") != 20
        or maturity.get("minimumConservativeEffectiveClustersPerStratum") != 20
        or maturity.get("qualitativeAgreementRequired") is not True
    ):
        raise RuntimeError("Turning-point contract is missing the frozen independent-maturity gate.")
    readiness = contract.get("candidateFeatureReadiness") or {}
    if (
        readiness.get("version") != "extreme-candidate-feature-readiness-v1"
        or readiness.get("populationFilteringByVenueForbidden") is not True
        or readiness.get("outcomeColumnsForbidden") is not True
        or "missing is never zero" not in str(readiness.get("missingValuePolicy", ""))
        or "availability" not in str(readiness.get("currentAuthority", ""))
    ):
        raise RuntimeError("Turning-point contract is missing the candidate-time feature-readiness boundary.")
    paths = contract.get("preExitPaths") or {}
    if (
        paths.get("version") != "extreme-pre-exit-path-v1"
        or paths.get("lagHours") != [1, 6, 24, 72]
        or paths.get("matchToleranceMinutes") != 22.5
        or paths.get("sameExposureEpisodeRequired") is not True
        or paths.get("originExtremeMembershipAtLagRequired") is not True
        or paths.get("matchedObservationMustPrecedeExit") is not True
        or paths.get("outcomeColumnsForbidden") is not True
        or "never impute" not in str(paths.get("missingHistoryPolicy", ""))
    ):
        raise RuntimeError("Turning-point contract is missing the frozen pre-exit path boundary.")
    compact = " ".join(
        line.strip() for line in primer_match.group(1).splitlines() if line.strip()
    )
    canonical_contract = json.dumps(contract, sort_keys=True, separators=(",", ":"))
    return {
        "version": version_match.group(1),
        "sha256": hashlib.sha256((text + "\n" + canonical_contract).encode()).hexdigest(),
        "compactPrimer": compact,
        "path": "docs/research_charter.md",
        "transitionContractPath": "docs/token_transition_contract.json",
        "transitionContract": contract,
    }

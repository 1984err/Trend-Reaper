from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from trend_reaper.hermes_analyst import build_evidence_packet
from trend_reaper.research_charter import load_research_charter


class ResearchCharterTests(unittest.TestCase):
    def test_loads_versioned_compact_primer(self) -> None:
        project_root = Path(__file__).resolve().parents[1]
        charter = load_research_charter(project_root)

        self.assertEqual(charter["version"], "3.4.0")
        self.assertEqual(len(charter["sha256"]), 64)
        self.assertIn("bottom-30 list", charter["compactPrimer"])
        self.assertEqual(charter["path"], "docs/research_charter.md")
        self.assertEqual(charter["transitionContractPath"], "docs/token_transition_contract.json")
        contract=charter["transitionContract"]
        self.assertEqual(contract["status"],"frozen_prospective")
        self.assertEqual(contract["contractVersion"],"extreme-turning-point-v1")
        self.assertEqual(set(contract["extremeLists"]["horizons"]),{"24h","7d"})
        self.assertEqual(contract["primaryChannel"]["origin"],"loser")
        self.assertEqual(contract["parallelChannel"]["origin"],"winner")
        self.assertEqual(contract["universe"]["minimum24hVolumeUsd"],50000)
        self.assertTrue(contract["universe"]["historicalInferenceFromTop200Forbidden"])
        self.assertIn("immediate confirmation",contract["primaryChannel"]["directJump"])
        self.assertFalse(contract["extremeLists"]["eligibleOrdinalIsTieBreaker"])
        self.assertIn("providerMarketCapRank",contract["extremeLists"]["ties"])
        self.assertIn("eligible ordinal",charter["compactPrimer"])
        self.assertEqual(contract["inferenceMaturity"]["minimumConservativeEffectiveClustersPerStratum"],20)
        self.assertIn("Independent-maturity rule",charter["compactPrimer"])
        self.assertTrue(contract["candidateFeatureReadiness"]["populationFilteringByVenueForbidden"])
        self.assertIn("Candidate-feature rule",charter["compactPrimer"])
        self.assertEqual(contract["preExitPaths"]["lagHours"],[1,6,24,72])
        self.assertIn("Pre-exit-path rule",charter["compactPrimer"])
        self.assertIn("direct origin-tail",charter["compactPrimer"])

    def test_evidence_packet_carries_supplied_charter(self) -> None:
        payload = {"generatedAt": "2026-08-23T00:00:00Z", "majorTrend": {}}
        charter = {
            "version": "1.0.0",
            "sha256": "a" * 64,
            "compactPrimer": "Test the study, not the market.",
            "path": "docs/research_charter.md",
        }
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "dashboard.json"
            source.write_text(json.dumps(payload), encoding="utf-8")
            packet = build_evidence_packet(source, charter=charter)

        self.assertEqual(packet["researchCharter"], charter)


if __name__ == "__main__":
    unittest.main()

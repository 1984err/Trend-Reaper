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

        self.assertEqual(charter["version"], "1.1.0")
        self.assertEqual(len(charter["sha256"]), 64)
        self.assertIn("point-in-time", charter["compactPrimer"])
        self.assertEqual(charter["path"], "docs/research_charter.md")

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

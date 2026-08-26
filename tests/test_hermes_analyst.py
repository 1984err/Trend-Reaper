from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from trend_reaper.hermes_analyst import _extract_report, _extract_memory, build_evidence_packet


class HermesAnalystTests(unittest.TestCase):
    def test_extracts_tagged_report(self) -> None:
        output = "banner\n<trend_reaper_report>\n## Decision summary\nWait.\n</trend_reaper_report>\nSession: abc"
        self.assertEqual(_extract_report(output), "## Decision summary\nWait.")

    def test_packet_excludes_trade_ledgers(self) -> None:
        payload = {
            "generatedAt": "2026-08-20T00:00:00Z",
            "majorTrend": {
                "status": "live", "latest": {"state": "cooling"},
                "marketContext": {"btc": {"ema_regime": "bull"}},
                "research": {"blockers": []}, "history": [],
                "assets": [{"coin": "A"}], "assetStrata":{"largestLosers":[{"coin":"L"}]},
            },
            "paperTrades": [{"coin": "PRIVATE_FULL_LEDGER"}],
            "recentTrades": [{"coin": "PRIVATE_RECENT_LEDGER"}],
        }
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "dashboard.json"
            source.write_text(json.dumps(payload), encoding="utf-8")
            packet = build_evidence_packet(source)
        encoded = json.dumps(packet)
        self.assertNotIn("PRIVATE_FULL_LEDGER", encoded)
        self.assertNotIn("PRIVATE_RECENT_LEDGER", encoded)
        self.assertEqual(packet["currentRegime"]["latest"]["state"], "cooling")
        self.assertEqual(packet["stratifiedAssetBehavior"]["largestLosers"][0]["coin"], "L")
        self.assertNotIn("assetBehaviorSample",packet)

    def test_extracts_structured_recommendations(self) -> None:
        output='<trend_reaper_memory>{"recommendations":[{"title":"Test breadth"}]}</trend_reaper_memory>'
        self.assertEqual(_extract_memory(output)["recommendations"][0]["title"],"Test breadth")


if __name__ == "__main__":
    unittest.main()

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

    def test_packet_excludes_trade_ledgers_and_legacy_btc_research(self) -> None:
        payload = {
            "generatedAt": "2026-08-20T00:00:00Z",
            "majorTrend": {
                "status": "live", "latest": {"capturedAt":"2026-08-20T00:00:00Z","assets":264,"signBreadthCounts":{"24h":{"positive":100,"negative":100,"role":"descriptive_sign_context_only"}}},
                "marketContext": {"btc": {"ema_regime": "bull"}},
                "outlook":{"legacySentinel":"OBSOLETE_BTC_OUTLOOK"},
                "research": {"activeTransitionResearch":{"contractVersion":"extreme-turning-point-v1","status":"collecting_ranked_extreme_transitions","phase":4,"extremeResearch":{"runs":2,"attemptStatuses":{"pending":3},"latestCounts":{"winner_24h":30,"loser_24h":30,"winner_7d":30,"loser_7d":30}}},"activeContract":{},"blockers":[]},
                "legacyResearchArchive":{"status":"archived_read_only","studyCount":5},
                "history": [{"legacySentinel":"OBSOLETE_REGIME_HISTORY"}],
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
        self.assertNotIn("OBSOLETE_BTC_OUTLOOK",encoded)
        self.assertNotIn("OBSOLETE_REGIME_HISTORY",encoded)
        self.assertNotIn('"btc"',encoded.lower())
        self.assertEqual(packet["activeStudy"]["contractVersion"],"extreme-turning-point-v1")
        self.assertEqual(packet["activeStudy"]["phase"],4)
        self.assertEqual(packet["activeStudy"]["extremeResearch"]["attemptStatuses"]["pending"],3)
        self.assertEqual(packet["activeStudy"]["extremeResearch"]["latestCounts"]["winner_24h"],30)
        self.assertNotIn("transitionDiscovery",packet["activeStudy"])
        self.assertNotIn("transitionValidation",packet["activeStudy"])
        self.assertEqual(packet["collectionStatus"]["universeCount"],264)
        self.assertEqual(packet["collectionStatus"]["signBreadthContext"]["24h"]["positive"],100)
        self.assertNotIn("breadthCounts",packet["collectionStatus"])
        self.assertEqual(packet["legacyResearchBoundary"]["status"],"archived_read_only")
        self.assertNotIn("currentRegime",packet)
        self.assertNotIn("researchStatus",packet)

    def test_extracts_structured_recommendations(self) -> None:
        output='<trend_reaper_memory>{"recommendations":[{"title":"Test breadth"}]}</trend_reaper_memory>'
        self.assertEqual(_extract_memory(output)["recommendations"][0]["title"],"Test breadth")


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from trend_reaper.hermes_analyst import _extract_report, build_evidence_packet


class HermesAnalystTests(unittest.TestCase):
    def test_extracts_tagged_report(self) -> None:
        output = "banner\n<trend_reaper_report>\n## Decision summary\nWait.\n</trend_reaper_report>\nSession: abc"
        self.assertEqual(_extract_report(output), "## Decision summary\nWait.")

    def test_packet_excludes_trade_ledgers(self) -> None:
        payload = {
            "generatedAt": "2026-08-20T00:00:00Z",
            "status": "ok",
            "latest": {"runId": 1},
            "marketContext": {"btc": {"ema_regime": "bull"}},
            "winners": [{"coin": "A"}],
            "losers": [{"coin": "B"}],
            "evaluations": [],
            "retrospectiveEvaluations": [],
            "learning": {"gameplan": []},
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
        self.assertEqual(packet["currentExtremes"]["winners"][0]["coin"], "A")


if __name__ == "__main__":
    unittest.main()

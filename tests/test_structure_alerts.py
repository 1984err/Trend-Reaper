from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from trend_reaper.structure_alerts import process_primary_structure_alert


class StructureAlertTests(unittest.TestCase):
    def test_alert_follows_exact_primary_structure_change(self) -> None:
        sent=[]
        with tempfile.TemporaryDirectory() as directory:
            database=Path(directory)/"alerts.db"
            baseline={"structure":"bullish","breadth7d":70,"slopes":{"breadth7d":0}}
            result=process_primary_structure_alert(database,run_id=1,observed_at="2026-01-01T00:00:00+00:00",market_state=baseline,configured=True,sender=lambda text: sent.append(text) or True)
            self.assertEqual(result["status"],"baseline_initialized")
            result=process_primary_structure_alert(database,run_id=2,observed_at="2026-01-01T00:15:00+00:00",market_state={"structure":"bearish_recovering","breadth7d":30,"slopes":{"breadth7d":12}},configured=True,sender=lambda text: sent.append(text) or True)
        self.assertEqual(result["status"],"alert_sent")
        self.assertEqual(len(sent),1)
        self.assertIn("Bullish → Bearish Recovering",sent[0])

    def test_unchanged_exact_structure_does_not_alert(self) -> None:
        sent=[]
        with tempfile.TemporaryDirectory() as directory:
            database=Path(directory)/"alerts.db"
            process_primary_structure_alert(database,run_id=1,observed_at="2026-01-01T00:00:00+00:00",market_state={"structure":"bearish","breadth7d":30,"slopes":{}},configured=True,sender=lambda text: sent.append(text) or True)
            result=process_primary_structure_alert(database,run_id=2,observed_at="2026-01-01T00:15:00+00:00",market_state={"structure":"bearish","breadth7d":29,"slopes":{"breadth7d":-2}},configured=True,sender=lambda text: sent.append(text) or True)
        self.assertEqual(result["status"],"unchanged")
        self.assertEqual(sent,[])


if __name__ == "__main__":
    unittest.main()

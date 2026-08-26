import json
import tempfile
import unittest
from pathlib import Path

from trend_reaper.candidates import load_candidates, save_candidates


class CandidateStorageTests(unittest.TestCase):
    def candidate(self):
        return {
            "id": "candidate-1", "name": "Test", "strategy": "winner_reversal_short",
            "signalSide": "winner", "direction": -1, "filters": {}, "thresholds": {},
            "tradePlan": {"target": 5, "stop": 8, "hours": 72, "amount": 100},
            "frozenAt": "2026-08-21T00:00:00+00:00",
        }

    def test_round_trip_and_atomic_replacement(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "candidates.json"
            self.assertEqual(save_candidates([self.candidate()], path), 1)
            self.assertEqual(load_candidates(path)[0]["id"], "candidate-1")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))[0]["direction"], -1)

    def test_rejects_duplicate_ids_and_invalid_direction(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "candidates.json"
            item = self.candidate()
            with self.assertRaises(ValueError):
                save_candidates([item, item], path)
            item["direction"] = 0
            with self.assertRaises(ValueError):
                save_candidates([item], path)


if __name__ == "__main__":
    unittest.main()

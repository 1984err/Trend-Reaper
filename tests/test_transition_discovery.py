from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_reaper.transition_discovery import (
    _benjamini_hochberg,
    _case_percentile,
    _cluster_summary,
    _eligible_before_freeze,
    _prospective_learning_fold,
    _split_blocks,
)


class TransitionDiscoveryTests(unittest.TestCase):
    def test_case_percentile_is_relative_to_same_risk_set(self) -> None:
        self.assertEqual(_case_percentile(list(range(10)), 9), 1.0)
        self.assertEqual(_case_percentile(list(range(10)), 0), 0.0)
        tied = [1.0] * 10
        self.assertEqual(_case_percentile(tied, 0), 0.5)

    def test_chronological_split_reserves_last_blocks_as_untouched_holdout(self) -> None:
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        rows = [
            {"event_id": index + 1, "event_at": (start + timedelta(hours=6 * index)).isoformat()}
            for index in range(10)
        ]
        folds, counts = _split_blocks(rows)
        self.assertEqual(counts, {"discovery": 6, "selection": 2, "holdout": 2})
        self.assertEqual(folds[1], "discovery")
        self.assertEqual(folds[7], "selection")
        self.assertEqual(folds[10], "holdout")

    def test_cluster_test_uses_exact_sign_flip_with_small_block_count(self) -> None:
        scores = [{"blockAt": f"block-{index}", "score": 0.2} for index in range(6)]
        result = _cluster_summary(scores)
        self.assertEqual(result["blocks"], 6)
        self.assertAlmostEqual(result["p"], 2 / 64)
        too_few = _cluster_summary(scores[:5])
        self.assertIsNone(too_few["p"])

    def test_benjamini_hochberg_is_monotone_and_bounded(self) -> None:
        items = [{"discoveryP": value} for value in (0.01, 0.04, 0.03, None)]
        _benjamini_hochberg(items)
        self.assertAlmostEqual(items[0]["discoveryQ"], 0.03)
        self.assertAlmostEqual(items[1]["discoveryQ"], 0.04)
        self.assertAlmostEqual(items[2]["discoveryQ"], 0.04)
        self.assertNotIn("discoveryQ", items[3])

    def test_prospective_blocks_receive_fixed_two_to_one_learning_assignment(self) -> None:
        start = "2026-01-01T00:00:00+00:00"
        self.assertEqual(_prospective_learning_fold("2026-01-01T01:00:00+00:00", start), "discovery")
        self.assertEqual(_prospective_learning_fold("2026-01-01T07:00:00+00:00", start), "discovery")
        self.assertEqual(_prospective_learning_fold("2026-01-01T13:00:00+00:00", start), "selection")
        self.assertEqual(_prospective_learning_fold("2026-01-01T19:00:00+00:00", start), "discovery")

    def test_candidate_stops_learning_after_its_exact_freeze(self) -> None:
        freeze = "2026-01-01T12:00:00+00:00"
        self.assertTrue(_eligible_before_freeze("2026-01-01T12:00:00+00:00", freeze))
        self.assertFalse(_eligible_before_freeze("2026-01-01T12:00:01+00:00", freeze))
        self.assertTrue(_eligible_before_freeze("2026-02-01T00:00:00+00:00", None))


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

import numpy as np

from trend_reaper.trend_model import SIMPLE_FEATURES, _model_metrics, _unresolved_counts


class TrendModelTests(unittest.TestCase):
    def test_outage_expired_outcome_is_censored_not_pending(self) -> None:
        started=datetime(2026,1,1,tzinfo=timezone.utc)
        pending,censored=_unresolved_counts([started],[None],started+timedelta(hours=18),12)
        self.assertEqual((pending,censored),(0,1))

    def test_ablation_returns_accuracy_brier_and_chronological_folds(self) -> None:
        rows=[]
        targets=[]
        for index in range(120):
            positive=index%3!=0
            rows.append({"btcReturn24h":1 if positive else -1,"breadth24h":70 if positive else 30,"moveConcentrationTop10":.2 if positive else .5})
            targets.append(1.0 if positive else 0.0)
        result=_model_metrics(rows,np.array(targets),SIMPLE_FEATURES)
        self.assertGreater(result["accuracy"],.9)
        self.assertLess(result["brier"],.1)
        self.assertGreaterEqual(len(result["folds"]),2)
        self.assertIn("brier",result["folds"][0])


if __name__ == "__main__":
    unittest.main()

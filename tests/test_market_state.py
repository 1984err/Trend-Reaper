from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_reaper.market_state import breadth_counts, classify_market, hourly_points, slope_pp


class MarketStateTests(unittest.TestCase):
    def test_hourly_downsample_prevents_snapshot_duplication(self) -> None:
        start=datetime(2026,1,1,tzinfo=timezone.utc); rows=[]
        for minute,value in ((0,10),(15,20),(60,30),(75,40)):
            rows.append({"capturedAt":(start+timedelta(minutes=minute)).isoformat(),"breadth7d":value})
        self.assertEqual([row["breadth7d"] for row in hourly_points(rows)],[20,40])

    def test_slope_is_change_in_percentage_points_over_six_hours(self) -> None:
        start=datetime(2026,1,1,tzinfo=timezone.utc)
        rows=[{"capturedAt":(start+timedelta(hours=i)).isoformat(),"breadth7d":50+i*2} for i in range(7)]
        self.assertAlmostEqual(slope_pp(rows,"breadth7d"),12)

    def test_bullish_pullback_and_rebound_are_separate_layers(self) -> None:
        latest={"breadth1h":72,"breadth24h":32,"breadth7d":86,"cgVolumeBreadth":39,"binanceVolumeBreadth":41,"hlVolumeBreadth":49,"oiIncreasingBreadth":48,"top50Breadth24h":20,"marketCapWeightedBreadth24h":6,"loserToWinnerShare":1,"winnerToLoserShare":4}
        state=classify_market(latest,{"breadth1h":None,"breadth24h":None,"breadth7d":None},{})
        self.assertEqual(state["structure"],"bullish")
        self.assertEqual(state["phase"],"pullback_rebounding")
        self.assertEqual(state["impulse"],"rebounding")
        self.assertEqual(state["confirmation"],"unconfirmed")
        self.assertIn("marketCapWeighted unavailable",state["confirmationText"])
        self.assertEqual(state["directionalClaim"]["status"],"withheld")

    def test_counts_preserve_winners_losers_and_unchanged(self) -> None:
        result=breadth_counts([{"change1h":1,"change24h":-1,"change7d":0},{"change1h":-1,"change24h":2,"change7d":3}])
        self.assertEqual(result["24h"],{"positive":1,"negative":1,"unchanged":0,"eligible":2,"role":"descriptive_sign_context_only"})


if __name__ == "__main__":
    unittest.main()

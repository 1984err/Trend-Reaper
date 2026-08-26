from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_reaper.market_context import _can_reuse_traditional


class MarketContextTests(unittest.TestCase):
    def test_cache_uses_feed_refresh_time_not_snapshot_time(self) -> None:
        now=datetime(2026,1,2,tzinfo=timezone.utc)
        previous={"captured_at":(now-timedelta(minutes=15)).isoformat(),"traditional_refreshed_at":(now-timedelta(hours=7)).isoformat()}
        self.assertFalse(_can_reuse_traditional(previous,now,6))

    def test_recent_feed_refresh_can_be_reused(self) -> None:
        now=datetime(2026,1,2,tzinfo=timezone.utc)
        previous={"traditional_refreshed_at":(now-timedelta(hours=2)).isoformat()}
        self.assertTrue(_can_reuse_traditional(previous,now,6))


if __name__ == "__main__":
    unittest.main()

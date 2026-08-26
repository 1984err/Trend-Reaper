import numpy as np
import pandas as pd
import unittest

from trend_reaper.backtest import simulate
from trend_reaper.config import StrategyConfig
from trend_reaper.strategy import build_decision_log
from trend_reaper.learning_engine import _simulate
from trend_reaper.pattern_funnel import build_pattern_funnel


def synthetic_bars(rows: int = 400) -> pd.DataFrame:
    index = pd.date_range("2024-01-01", periods=rows, freq="4h", tz="UTC")
    close = 100 * np.exp(np.linspace(0, 0.6, rows) + 0.025 * np.sin(np.arange(rows) / 5))
    open_ = np.r_[close[0], close[:-1]]
    high = np.maximum(open_, close) * 1.006
    low = np.minimum(open_, close) * 0.994
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": 1000.0}, index=index)


class EngineTests(unittest.TestCase):
    def test_pattern_funnel_finds_stable_subgroup_when_parent_is_weak(self):
        signals = []
        for index in range(300):
            strong = index % 10 < 3
            start = 100.0
            change = 0.01 if strong else -0.012
            bars = [[start, start * (1.03 if strong else 1.005), start * (.995 if strong else .98), start * (1 + change * (hour + 1) / 72)] for hour in range(72)]
            signals.append({"id": index, "source": "backfill", "signal_side": "winner", "signal_window": "24h", "coin": f"C{index % 30}", "signal_time": f"2026-01-{index // 24 + 1:02d}T{index % 24:02d}:00:00+00:00", "signal_rank": index % 50 + 1, "signal_change_1h": 1 if strong else -1, "signal_change_24h": 10, "signal_change_7d": 5, "cg_volume": 1_000_000 + index, "hl_day_notional_volume": 100_000 + index, "bars": bars})
        report = build_pattern_funnel(signals)
        continuation = next(item for item in report["strategies"] if item["strategy"] == "winner_continuation_long_24h")
        self.assertLess(continuation["parentValidation"]["average72h"], 0)
        matching = [item for item in continuation["challengers"] if "1h momentum positive" in item["conditions"]]
        self.assertTrue(matching)
        self.assertEqual(matching[0]["status"], "challenger")
        self.assertGreater(matching[0]["liftVsParent"], 0)

    def test_learning_outcome_uses_next_open_and_conservative_same_bar_stop(self):
        bars = [
            ["2026-01-01T01:00:00+00:00", 100.0, 110.0, 90.0, 101.0],
            ["2026-01-01T02:00:00+00:00", 101.0, 102.0, 99.0, 100.0],
        ]
        result, reason = _simulate(bars, 1, 5, 8, 72)
        self.assertEqual(reason, "stop")
        self.assertAlmostEqual(result, -0.081)

    def test_signal_history_does_not_change_when_future_is_appended(self):
        config = StrategyConfig(channel_lookback=60)
        bars = synthetic_bars()
        first = build_decision_log(bars.iloc[:300], config)
        extended = build_decision_log(bars, config).iloc[:300]
        pd.testing.assert_series_equal(first["signal"], extended["signal"])
        pd.testing.assert_series_equal(first["lane_lower"], extended["lane_lower"])

    def test_simulator_outputs_auditable_summary(self):
        decisions, trades, summary = simulate(synthetic_bars(), StrategyConfig(channel_lookback=60))
        self.assertEqual(len(decisions), 400)
        self.assertIn("decision_reason", decisions.columns)
        self.assertEqual(summary["trades"], len(trades))
        self.assertGreater(summary["ending_equity"], 0)
        self.assertLessEqual(len(trades), int(decisions["signal"].sum()))


if __name__ == "__main__":
    unittest.main()

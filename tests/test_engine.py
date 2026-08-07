import numpy as np
import pandas as pd
import unittest

from trend_reaper.backtest import simulate
from trend_reaper.config import StrategyConfig
from trend_reaper.strategy import build_decision_log


def synthetic_bars(rows: int = 400) -> pd.DataFrame:
    index = pd.date_range("2024-01-01", periods=rows, freq="4h", tz="UTC")
    close = 100 * np.exp(np.linspace(0, 0.6, rows) + 0.025 * np.sin(np.arange(rows) / 5))
    open_ = np.r_[close[0], close[:-1]]
    high = np.maximum(open_, close) * 1.006
    low = np.minimum(open_, close) * 0.994
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": 1000.0}, index=index)


class EngineTests(unittest.TestCase):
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

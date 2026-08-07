import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trend_reaper.settings import load_local_env
from trend_reaper.universe import match_markets, normalized_symbol, rank_extremes
from trend_reaper.snapshot_store import save_market_context, save_snapshot, update_forward_outcomes


class CollectorTests(unittest.TestCase):
    def test_local_env_parser(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env.local"
            path.write_text("# private\nCOINGECKO_API_KEY=test-key\n", encoding="utf-8")
            old = os.environ.pop("COINGECKO_API_KEY", None)
            try:
                loaded = load_local_env(path)
                self.assertEqual(loaded["COINGECKO_API_KEY"], "test-key")
                self.assertEqual(os.environ["COINGECKO_API_KEY"], "test-key")
            finally:
                os.environ.pop("COINGECKO_API_KEY", None)
                if old is not None:
                    os.environ["COINGECKO_API_KEY"] = old

    def test_multiplier_symbols(self):
        self.assertEqual(normalized_symbol("kPEPE"), ("PEPE", 1000.0))
        self.assertEqual(normalized_symbol("BTC"), ("BTC", 1.0))

    def test_matching_excludes_hip3_and_ranks(self):
        cg = [
            {"id": "bitcoin", "symbol": "btc", "market_cap_rank": 1, "current_price": 100, "price_change_percentage_24h_in_currency": -5},
            {"id": "pepe", "symbol": "pepe", "market_cap_rank": 30, "current_price": 0.1, "price_change_percentage_24h_in_currency": 8},
        ]
        hl = [
            {"coin": "BTC", "dex": "", "symbol": "BTC", "mark_price": "100"},
            {"coin": "kPEPE", "dex": "", "symbol": "kPEPE", "mark_price": "100"},
            {"coin": "xyz:XYZ100", "dex": "xyz", "symbol": "XYZ100", "mark_price": "30000"},
        ]
        matches = match_markets(cg, hl)
        self.assertEqual({item["coin"] for item in matches}, {"BTC", "kPEPE"})
        ranked = rank_extremes(matches)
        self.assertEqual(ranked[0]["coin"], "BTC")
        self.assertEqual(ranked[0]["side"], "loser")

    def test_forward_return_is_labelled_only_after_horizon(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "test.db"
            base = datetime(2026, 1, 1, tzinfo=timezone.utc)
            item = {"side": "loser", "extreme_rank": 1, "coin": "BTC", "cg_id": "bitcoin", "symbol": "BTC", "hl_mark_price": 100}
            save_snapshot(database, 1, 1, [item], captured_at=base)
            self.assertEqual(update_forward_outcomes(database, (1,)), 0)
            save_snapshot(database, 1, 1, [{**item, "hl_mark_price": 105}], captured_at=base + timedelta(hours=1))
            self.assertEqual(update_forward_outcomes(database, (1,)), 1)

    def test_market_context_is_attached_to_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "test.db"
            base = datetime(2026, 1, 1, tzinfo=timezone.utc)
            item = {"side": "loser", "extreme_rank": 1, "coin": "BTC", "cg_id": "bitcoin", "symbol": "BTC", "hl_mark_price": 100}
            run_id = save_snapshot(database, 1, 1, [item], captured_at=base)
            save_market_context(database, run_id, {
                "captured_at": base.isoformat(), "errors": {},
                "btc": {"price": 100, "return_24h": .01, "return_7d": .02, "ema50_4h": 99, "ema200_4h": 95, "ema_regime": "bull"},
                "sp500": {"close": 6000, "return_1d": .001, "return_5d": .01, "sma50": 5900, "sma200": 5700, "sma_regime": "bull"},
                "vix": {"level": 15, "change_1d": -.05}, "us10y": {"level": 4.2, "change_5d": .01},
            })
            import sqlite3
            from contextlib import closing
            with closing(sqlite3.connect(database)) as connection:
                row = connection.execute("SELECT btc_ema_regime,vix_level,us10y_level FROM market_context WHERE run_id=?", (run_id,)).fetchone()
            self.assertEqual(row, ("bull", 15.0, 4.2))


if __name__ == "__main__":
    unittest.main()

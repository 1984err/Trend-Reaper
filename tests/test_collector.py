import os
import sqlite3
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from trend_reaper.settings import load_local_env
from trend_reaper.universe import match_markets, normalized_symbol, rank_extremes, rank_research_signals
from trend_reaper.snapshot_store import save_market_context, save_snapshot, update_forward_outcomes
from trend_reaper.paper_simulator import update_probe_simulator
from trend_reaper.market_clients import _json_request, fetch_hyperliquid_perp_markets
from trend_reaper.evaluation import evaluate_hypotheses
from trend_reaper.retrospective import RetrospectiveSignal, simulate_signal
from trend_reaper.notifications import send_telegram
from trend_reaper.alert_rules import matches_alert_rule
from trend_reaper.fast_monitor import run_fast_monitor
from trend_reaper.prospective_scenarios import sync_prospective_scenarios


class CollectorTests(unittest.TestCase):
    def test_broad_catalog_has_no_move_or_volume_admission_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "catalog.db"
            now = datetime(2026, 1, 1, tzinfo=timezone.utc)
            items = [
                {"side": "winner", "extreme_rank": 50, "coin": "SMALL", "cg_id": "small", "symbol": "SMALL", "change_24h": 0.2, "total_volume": 10, "hl_day_notional_volume": 5, "hl_mark_price": 1},
                {"side": "winner", "extreme_rank": 51, "coin": "OUTSIDE", "cg_id": "outside", "symbol": "OUT", "change_24h": 0.1, "total_volume": 1, "hl_day_notional_volume": 1, "hl_mark_price": 1},
            ]
            run_id = save_snapshot(database, 2, 2, items, captured_at=now)
            save_market_context(database, run_id, {"captured_at": now.isoformat(), "errors": {}})
            result = sync_prospective_scenarios(database, current_run_id=run_id, max_enrich=0)
            self.assertEqual(result["inserted"], 1)
            with closing(sqlite3.connect(database)) as connection:
                row = connection.execute("SELECT coin,signal_rank,signal_change_24h,catalog_version FROM prospective_scenario_signals").fetchone()
                self.assertEqual(row, ("SMALL", 50, 0.2, "directional_24h_7d_v4"))

    @patch("trend_reaper.fast_monitor.send_telegram")
    @patch("trend_reaper.fast_monitor.load_latest_market_context", return_value={})
    @patch("trend_reaper.fast_monitor._primary_hyperliquid_markets", return_value=[])
    @patch("trend_reaper.fast_monitor.fetch_coingecko_markets_by_ids", return_value=[])
    @patch("trend_reaper.fast_monitor.require_coingecko_key", return_value="test")
    @patch("trend_reaper.fast_monitor._latest_known_ids", return_value=[])
    @patch("trend_reaper.fast_monitor.load_alert_rules", return_value=[])
    def test_fast_monitor_has_no_hidden_fallback_rule(self, _rules, _ids, _key, _cg, _hl, _context, send):
        with tempfile.TemporaryDirectory() as temporary:
            result = run_fast_monitor(Path(temporary) / "fast.db", Path(temporary) / "catalog.db")
        self.assertEqual(result["rules"], 0)
        self.assertEqual(result["qualified"], 0)
        send.assert_not_called()

    @patch("trend_reaper.fast_monitor.send_telegram", return_value=True)
    @patch("trend_reaper.fast_monitor.telegram_settings", return_value=("token", "chat"))
    @patch("trend_reaper.fast_monitor.load_latest_market_context", return_value={})
    @patch("trend_reaper.fast_monitor.rank_research_signals")
    @patch("trend_reaper.fast_monitor.match_markets", return_value=[])
    @patch("trend_reaper.fast_monitor._primary_hyperliquid_markets", return_value=[])
    @patch("trend_reaper.fast_monitor.fetch_coingecko_markets_by_ids", return_value=[])
    @patch("trend_reaper.fast_monitor.require_coingecko_key", return_value="test")
    @patch("trend_reaper.fast_monitor._latest_known_ids", return_value=["test"])
    @patch("trend_reaper.fast_monitor.load_alert_rules")
    def test_saved_fast_rule_is_not_blocked_by_legacy_strategy_env_filter(self, rules, _ids, _key, _cg, _hl, _match, rank, _context, _settings, send):
        rules.return_value = [{
            "id": "custom-loser", "name": "Custom loser", "enabled": True,
            "strategy": "loser_continuation_short", "signalSide": "loser", "direction": -1,
            "filters": {"minRank": 1, "maxRank": 50, "minMove": 0},
            "thresholds": {},
        }]
        rank.return_value = [{
            "side": "loser", "extreme_rank": 1, "coin": "TEST", "change_1h": -1,
            "change_24h": -10, "change_7d": -5, "total_volume": 1_000_000,
            "hl_day_notional_volume": 500_000, "hl_mark_price": 1,
        }]
        with patch.dict(os.environ, {"TELEGRAM_ALERT_STRATEGIES": "winner_reversal_short"}):
            with tempfile.TemporaryDirectory() as temporary:
                result = run_fast_monitor(Path(temporary) / "fast.db", Path(temporary) / "catalog.db")
        self.assertEqual(result["alertsSent"], 1)
        send.assert_called_once()

    def test_saved_alert_rule_uses_exact_market_filters(self):
        rule = {
            "signalSide": "winner",
            "filters": {"minRank": 4, "maxRank": 10, "minMove": 8, "oneHour": "positive", "sevenDay": "positive", "funding": "nonpositive", "btcMove": "positive", "btcRegime": "bull", "hlVolume": "below", "cgVolume": "above", "asset": ""},
            "thresholds": {"hlVolumeMedian": 5_000_000, "cgVolumeMedian": 20_000_000},
        }
        item = {"side": "winner", "extreme_rank": 4, "change_1h": 1.2, "change_24h": 12, "change_7d": 8, "hl_funding": -0.001, "hl_day_notional_volume": 4_000_000, "total_volume": 30_000_000, "coin": "TEST"}
        self.assertTrue(matches_alert_rule(item, rule, {"return_24h": 0.01, "ema_regime": "bull"}))
        self.assertFalse(matches_alert_rule({**item, "extreme_rank": 3}, rule, {"return_24h": 0.01, "ema_regime": "bull"}))
        self.assertFalse(matches_alert_rule({**item, "hl_day_notional_volume": 6_000_000}, rule, {"return_24h": 0.01, "ema_regime": "bull"}))

    @patch("trend_reaper.market_clients._json_request")
    def test_hyperliquid_collector_uses_only_primary_market_request(self, request):
        request.return_value = [
            {"universe": [{"name": "BTC", "maxLeverage": 40}, {"name": "OLD", "isDelisted": True}]},
            [{"markPx": "100", "dayNtlVlm": "2000000"}, {"markPx": "1"}],
        ]
        markets = fetch_hyperliquid_perp_markets()
        self.assertEqual(request.call_count, 1)
        self.assertEqual(request.call_args.kwargs["body"], {"type": "metaAndAssetCtxs"})
        self.assertEqual([market["coin"] for market in markets], ["BTC"])
        self.assertEqual(markets[0]["dex"], "")

    @patch("trend_reaper.notifications.telegram_settings", return_value=None)
    def test_telegram_is_optional(self, _settings):
        self.assertFalse(send_telegram("test"))

    def test_retrospective_uses_next_open_and_conservative_ambiguous_bar(self):
        index = pd.date_range("2026-01-01", periods=3, freq="h", tz="UTC")
        frame = pd.DataFrame(
            {"open": [100, 100, 100], "high": [101, 110, 101], "low": [99, 90, 99], "close": [100, 100, 100]},
            index=index,
        )
        signal = RetrospectiveSignal("TEST", "winner", 1, index[0], 1, 10, 20, 20_000_000, 2_000_000, None)
        result = simulate_signal(signal, frame, 1)
        self.assertEqual(result["entry_time"], index[1].isoformat())
        self.assertEqual(result["exit_reason"], "stop")
        self.assertEqual(result["ambiguous_bar"], 1)

    def test_evaluation_freezes_discovery_and_separates_validation(self):
        trades = []
        for index in range(35):
            trades.append({
                "id": index + 1, "strategy": "winner_reversal_short", "status": "closed",
                "coin": f"COIN{index % 20}", "exit_time": f"2026-01-{index % 28 + 1:02d}T00:00:00+00:00",
                "return_pct": .05 if index % 3 else -.08, "pnl": 5 if index % 3 else -8,
                "exit_reason": "target" if index % 3 else "stop", "signal_rank": index % 20 + 1,
                "signal_change_1h": 1 if index % 2 else -1, "signal_change_7d": 10,
                "hl_funding": .0001, "btc_ema_regime": "bull", "btc_return_24h": .01,
                "hl_day_notional_volume": 2_000_000 + index, "total_volume": 20_000_000 + index,
            })
        result = next(item for item in evaluate_hypotheses(trades) if item["strategy"] == "winner_reversal_short")
        self.assertEqual(result["discovery"]["trades"], 30)
        self.assertEqual(result["validation"]["trades"], 5)
        self.assertEqual(len(result["discoveryTradeIds"]), 30)
        self.assertIn(result["status"], {"validation", "needs_review"})

    def test_json_request_retries_temporary_http_failure(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b'{"ok": true}'

        temporary = urllib.error.HTTPError("https://example.test", 429, "rate limited", {}, None)
        with patch("trend_reaper.market_clients.urllib.request.urlopen", side_effect=[temporary, Response()]) as opener:
            with patch("trend_reaper.market_clients.time.sleep"):
                self.assertEqual(_json_request("https://example.test"), {"ok": True})
        self.assertEqual(opener.call_count, 2)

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

    def test_winners_and_losers_are_directional_and_never_overlap(self):
        rows = [
            {"coin": "UP", "change_24h": 5.0},
            {"coin": "UP_SMALL", "change_24h": 0.1},
            {"coin": "FLAT", "change_24h": 0.0},
            {"coin": "DOWN_SMALL", "change_24h": -0.1},
            {"coin": "DOWN", "change_24h": -5.0},
        ]
        ranked = rank_extremes(rows, limit=100)
        winners = [item for item in ranked if item["side"] == "winner"]
        losers = [item for item in ranked if item["side"] == "loser"]
        self.assertEqual([item["coin"] for item in winners], ["UP", "UP_SMALL"])
        self.assertEqual([item["coin"] for item in losers], ["DOWN", "DOWN_SMALL"])
        self.assertTrue(all(item["change_24h"] > 0 for item in winners))
        self.assertTrue(all(item["change_24h"] < 0 for item in losers))
        self.assertFalse({item["coin"] for item in winners} & {item["coin"] for item in losers})

    def test_research_piles_are_independent_for_24h_and_7d(self):
        rows = [
            {"coin": "A", "change_24h": -5.0, "change_7d": 20.0},
            {"coin": "B", "change_24h": 4.0, "change_7d": -10.0},
        ]
        membership = {(x["coin"], x["signal_window"], x["side"]) for x in rank_research_signals(rows)}
        self.assertEqual(membership, {("A", "24h", "loser"), ("A", "7d", "winner"), ("B", "24h", "winner"), ("B", "7d", "loser")})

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

    def test_paper_simulator_tests_both_sides_of_market_extremes(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "test.db"
            base = datetime(2026, 1, 1, tzinfo=timezone.utc)
            common = {"market_cap_rank": 10, "total_volume": 20_000_000, "hl_day_notional_volume": 2_000_000}
            items = [
                {**common, "side": "loser", "extreme_rank": 1, "coin": "DOWN", "cg_id": "down", "symbol": "DOWN", "change_24h": -12, "hl_mark_price": 100},
                {**common, "side": "winner", "extreme_rank": 1, "coin": "UP", "cg_id": "up", "symbol": "UP", "change_24h": 12, "hl_mark_price": 100},
            ]
            run_id = save_snapshot(database, 2, 2, items, captured_at=base)
            result = update_probe_simulator(database, run_id)
            self.assertEqual(result["pending"], 4)
            import sqlite3
            from contextlib import closing
            with closing(sqlite3.connect(database)) as connection:
                strategies = {row[0] for row in connection.execute("SELECT strategy FROM paper_trades")}
            self.assertEqual(strategies, {
                "loser_rebound_long", "loser_continuation_short",
                "winner_continuation_long", "winner_reversal_short",
            })

    def test_paper_trade_uses_full_market_price_after_leaving_ranked_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "test.db"
            base = datetime(2026, 1, 1, tzinfo=timezone.utc)
            common = {"market_cap_rank": 10, "total_volume": 20_000_000, "hl_day_notional_volume": 2_000_000}
            signal = {**common, "side": "winner", "extreme_rank": 1, "coin": "ACE", "cg_id": "ace", "symbol": "ACE", "change_24h": 12, "hl_mark_price": 100}
            first = save_snapshot(database, 1, 1, [signal], captured_at=base)
            update_probe_simulator(database, first, market_prices={"ACE": 100})

            unrelated = {**common, "side": "winner", "extreme_rank": 1, "coin": "OTHER", "cg_id": "other", "symbol": "OTHER", "change_24h": 1, "hl_mark_price": 50}
            second = save_snapshot(database, 1, 2, [unrelated], captured_at=base + timedelta(hours=1))
            opened = update_probe_simulator(database, second, market_prices={"ACE": 101, "OTHER": 50})
            self.assertEqual(opened["opened"], 2)

            third = save_snapshot(database, 1, 2, [unrelated], captured_at=base + timedelta(hours=74))
            closed = update_probe_simulator(database, third, market_prices={"ACE": 103, "OTHER": 50})
            self.assertEqual(closed["closed"], 2)
            import sqlite3
            from contextlib import closing
            with closing(sqlite3.connect(database)) as connection:
                rows = connection.execute(
                    "SELECT status,exit_reason,exit_price FROM paper_trades WHERE coin='ACE'"
                ).fetchall()
            self.assertEqual(rows, [("closed", "time", 103.0), ("closed", "time", 103.0)])


if __name__ == "__main__":
    unittest.main()

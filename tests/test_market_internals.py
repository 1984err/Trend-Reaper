from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trend_reaper.market_internals import risk_sensitive_top, save_market_internals, load_feature_history
from trend_reaper.metric_integrity import load_metric_integrity_summary


class MarketInternalsTests(unittest.TestCase):
    def test_risk_universe_excludes_stables_and_wrapped_assets(self) -> None:
        markets=[
            {"id":"bitcoin","symbol":"btc","name":"Bitcoin","market_cap_rank":1,"current_price":100},
            {"id":"tether","symbol":"usdt","name":"Tether","market_cap_rank":2,"current_price":1},
            {"id":"wrapped-bitcoin","symbol":"wbtc","name":"Wrapped Bitcoin","market_cap_rank":3,"current_price":100},
            {"id":"solana","symbol":"sol","name":"Solana","market_cap_rank":4,"current_price":10},
        ]
        self.assertEqual([x["id"] for x in risk_sensitive_top(markets)], ["bitcoin","solana"])

    def test_snapshot_keeps_coingecko_universe_independent_of_exchange_coverage(self) -> None:
        markets=[]
        for rank in range(1,4):
            markets.append({"id":f"coin-{rank}","symbol":f"c{rank}","name":f"Coin {rank}","market_cap_rank":rank,"current_price":rank,"price_change_percentage_1h_in_currency":1,"price_change_percentage_24h_in_currency":rank-2,"price_change_percentage_7d_in_currency":2,"market_cap":1000/rank,"total_volume":100})
        binance=[{"symbol":"C1USDT","lastPrice":"1","quoteVolume":"1000","count":10}]
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"test.db"
            result=save_market_internals(path,legacy_run_id=1,coingecko=markets,binance=binance,hyperliquid=[])
            history=load_feature_history(path)
        self.assertEqual(result["features"]["universeCount"],3)
        self.assertAlmostEqual(result["features"]["binanceCoverage"],100/3)
        self.assertEqual(history[0]["breadth24h"],100/3)
        self.assertEqual(history[0]["calculationVersion"],"market-internals-v2")
        self.assertTrue(history[0]["lineage"]["universe"]["membershipArchived"])
        self.assertIsNone(history[0]["hlVolumeBreadth"])
        self.assertEqual(result["features"]["marketCapLargestConstituent"],"C1")
        self.assertAlmostEqual(result["features"]["marketCapLargestWeightShare"],1000/(1000+500+1000/3)*100)
        self.assertIsNotNone(result["features"]["marketCapBreadthLeaveLargestImpact"])

    def test_integrity_audit_passes_twenty_independent_boundaries(self) -> None:
        markets=[
            {"id":"bitcoin","symbol":"btc","name":"Bitcoin","market_cap_rank":1,"current_price":100,"price_change_percentage_1h_in_currency":1,"price_change_percentage_24h_in_currency":2,"price_change_percentage_7d_in_currency":3,"market_cap":1000,"total_volume":100},
            {"id":"coin-2","symbol":"c2","name":"Coin 2","market_cap_rank":2,"current_price":10,"price_change_percentage_1h_in_currency":-1,"price_change_percentage_24h_in_currency":-2,"price_change_percentage_7d_in_currency":1,"market_cap":500,"total_volume":50},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"audit.db"; started=datetime(2026,1,1,tzinfo=timezone.utc)
            for index in range(20):
                save_market_internals(path,legacy_run_id=index+1,coingecko=markets,binance=[],hyperliquid=[],captured_at=started+timedelta(hours=index))
            audit=load_metric_integrity_summary(path)
        self.assertEqual(audit["status"],"passed")
        self.assertEqual(audit["passedBoundaries"],20)
        self.assertEqual(audit["failedBoundaries"],0)

    def test_six_hour_acceleration_is_withheld_across_a_gap(self) -> None:
        market={"id":"bitcoin","symbol":"btc","name":"Bitcoin","market_cap_rank":1,"current_price":100,"price_change_percentage_1h_in_currency":1,"price_change_percentage_24h_in_currency":2,"price_change_percentage_7d_in_currency":3,"market_cap":1000,"total_volume":100}
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"gap.db"; started=datetime(2026,1,1,tzinfo=timezone.utc)
            save_market_internals(path,legacy_run_id=1,coingecko=[market],binance=[],hyperliquid=[],captured_at=started)
            result=save_market_internals(path,legacy_run_id=2,coingecko=[market],binance=[],hyperliquid=[],captured_at=started+timedelta(hours=10))
        self.assertIsNone(result["features"]["breadthAcceleration6h"])


if __name__ == "__main__":
    unittest.main()

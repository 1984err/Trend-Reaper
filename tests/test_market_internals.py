from __future__ import annotations

import tempfile
import unittest
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trend_reaper.market_internals import risk_sensitive_top, save_market_internals, load_feature_history, load_source_inventory
from trend_reaper.metric_integrity import load_metric_integrity_summary


class MarketInternalsTests(unittest.TestCase):
    def test_universe_derivation_records_every_received_row_and_gate_reason(self) -> None:
        markets=[
            {"id":"eligible-1","symbol":"e1","name":"Eligible 1","market_cap_rank":1,"current_price":10,"total_volume":100000,"price_change_percentage_24h_in_currency":1,"price_change_percentage_7d_in_currency":2},
            {"id":"low-volume","symbol":"lv","name":"Low Volume","market_cap_rank":2,"current_price":10,"total_volume":49999,"price_change_percentage_24h_in_currency":1,"price_change_percentage_7d_in_currency":2},
            {"id":"missing-price","symbol":"mp","name":"Missing Price","market_cap_rank":3,"current_price":None,"total_volume":100000},
            {"id":"missing-volume","symbol":"mv","name":"Missing Volume","market_cap_rank":4,"current_price":10,"total_volume":None},
            {"id":"eligible-2","symbol":"e2","name":"Eligible 2","market_cap_rank":5,"current_price":10,"total_volume":100000,"price_change_percentage_24h_in_currency":None,"price_change_percentage_7d_in_currency":2},
            {"id":"outside","symbol":"out","name":"Outside","market_cap_rank":301,"current_price":10,"total_volume":100000},
            {"id":"missing-rank","symbol":"mr","name":"Missing Rank","market_cap_rank":None,"current_price":10,"total_volume":100000},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"derivation.db"
            result=save_market_internals(path,legacy_run_id=1,coingecko=markets,binance=[],hyperliquid=[],require_extreme_universe=False)
            connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row
            run=dict(connection.execute("SELECT * FROM universe_derivation_runs").fetchone())
            rows=[dict(row) for row in connection.execute("SELECT * FROM universe_derivation_rows ORDER BY source_position")]
            stored_assets=[tuple(row) for row in connection.execute("SELECT cg_id,universe_rank FROM internals_assets ORDER BY universe_rank")]
            connection.close()
        self.assertEqual(result["universeDerivation"]["receivedRows"],7)
        self.assertEqual((run["received_rows"],run["top_300_rows"],run["eligible_rows"],run["excluded_rows"]),(7,5,2,5))
        self.assertEqual(stored_assets,[("eligible-1",1),("eligible-2",2)])
        self.assertEqual([row["exclusion_reason"] for row in rows],[None,"below_volume_floor","missing_price","missing_volume",None,"outside_top_300","missing_market_cap_rank"])
        self.assertEqual(rows[4]["has_finite_24h_return"],0)
        self.assertEqual(rows[4]["has_finite_7d_return"],1)

    def test_risk_universe_excludes_stables_and_wrapped_assets(self) -> None:
        markets=[
            {"id":"bitcoin","symbol":"btc","name":"Bitcoin","market_cap_rank":1,"current_price":100},
            {"id":"tether","symbol":"usdt","name":"Tether","market_cap_rank":2,"current_price":1},
            {"id":"wrapped-bitcoin","symbol":"wbtc","name":"Wrapped Bitcoin","market_cap_rank":3,"current_price":100},
            {"id":"solana","symbol":"sol","name":"Solana","market_cap_rank":4,"current_price":10},
        ]
        self.assertEqual([x["id"] for x in risk_sensitive_top(markets)], ["bitcoin","solana"])

    def test_risk_universe_excludes_new_stables_and_tokenized_funds(self) -> None:
        markets=[
            {"id":"bitcoin","symbol":"btc","name":"Bitcoin","market_cap_rank":1,"current_price":100},
            {"id":"usd1-wlfi","symbol":"usd1","name":"USD1","market_cap_rank":2,"current_price":1},
            {"id":"blackrock-usd-institutional-digital-liquidity-fund","symbol":"buidl","name":"BlackRock USD Institutional Digital Liquidity Fund","market_cap_rank":3,"current_price":1},
            {"id":"eutbl","symbol":"eutbl","name":"Spiko EU T-Bills Money Market Fund","market_cap_rank":4,"current_price":1},
            {"id":"solana","symbol":"sol","name":"Solana","market_cap_rank":5,"current_price":10},
        ]
        self.assertEqual([x["id"] for x in risk_sensitive_top(markets)],["bitcoin","solana"])

    def test_snapshot_keeps_coingecko_universe_independent_of_exchange_coverage(self) -> None:
        markets=[]
        for rank in range(1,4):
            markets.append({"id":f"coin-{rank}","symbol":f"c{rank}","name":f"Coin {rank}","market_cap_rank":rank,"current_price":rank,"price_change_percentage_1h_in_currency":1,"price_change_percentage_24h_in_currency":rank-2,"price_change_percentage_7d_in_currency":2,"market_cap":1000/rank,"total_volume":100000,"high_24h":rank+1,"low_24h":rank-1})
        binance=[{"symbol":"C1USDT","lastPrice":"1","quoteVolume":"1000","count":10,"highPrice":"1.1","lowPrice":".9","bidPrice":".99","askPrice":"1.01"}]
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"test.db"
            result=save_market_internals(path,legacy_run_id=1,coingecko=markets,binance=binance,hyperliquid=[],require_extreme_universe=False)
            history=load_feature_history(path)
            inventory=load_source_inventory(path)
            connection=sqlite3.connect(path)
            stored=connection.execute("SELECT cg_high_24h,binance_high_price,source_payload_json FROM internals_assets WHERE cg_id='coin-1'").fetchone()
            connection.close()
        self.assertEqual(result["features"]["universeCount"],3)
        self.assertAlmostEqual(result["features"]["binanceCoverage"],100/3)
        self.assertEqual(history[0]["breadth24h"],100/3)
        self.assertEqual(history[0]["calculationVersion"],"market-internals-v4-extreme-top300")
        self.assertTrue(history[0]["lineage"]["universe"]["membershipArchived"])
        self.assertIsNone(history[0]["hlVolumeBreadth"])
        self.assertEqual(result["features"]["marketCapLargestConstituent"],"C1")
        self.assertAlmostEqual(result["features"]["marketCapLargestWeightShare"],1000/(1000+500+1000/3)*100)
        self.assertIsNotNone(result["features"]["marketCapBreadthLeaveLargestImpact"])
        self.assertNotIn("loserToWinnerShare",result["features"])
        self.assertEqual(inventory["sources"]["binance"]["matchedAssets"],1)
        self.assertEqual(inventory["sources"]["hyperliquid"]["status"],"empty")
        high=next(item for item in inventory["fields"] if item["source"]=="coingecko" and item["field_name"]=="high_24h")
        self.assertEqual(high["available_count"],3)
        self.assertEqual(stored[0],2)
        self.assertEqual(stored[1],1.1)
        self.assertIn('"high24h":2.0',stored[2])

    def test_integrity_audit_passes_twenty_independent_boundaries(self) -> None:
        markets=[
            {"id":"bitcoin","symbol":"btc","name":"Bitcoin","market_cap_rank":1,"current_price":100,"price_change_percentage_1h_in_currency":1,"price_change_percentage_24h_in_currency":2,"price_change_percentage_7d_in_currency":3,"market_cap":1000,"total_volume":100000},
            {"id":"coin-2","symbol":"c2","name":"Coin 2","market_cap_rank":2,"current_price":10,"price_change_percentage_1h_in_currency":-1,"price_change_percentage_24h_in_currency":-2,"price_change_percentage_7d_in_currency":1,"market_cap":500,"total_volume":50000},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"audit.db"; started=datetime(2026,1,1,tzinfo=timezone.utc)
            for index in range(20):
                save_market_internals(path,legacy_run_id=index+1,coingecko=markets,binance=[],hyperliquid=[],captured_at=started+timedelta(hours=index),require_extreme_universe=False)
            audit=load_metric_integrity_summary(path)
        self.assertEqual(audit["status"],"passed")
        self.assertEqual(audit["passedBoundaries"],20)
        self.assertEqual(audit["failedBoundaries"],0)

    def test_six_hour_acceleration_is_withheld_across_a_gap(self) -> None:
        market={"id":"bitcoin","symbol":"btc","name":"Bitcoin","market_cap_rank":1,"current_price":100,"price_change_percentage_1h_in_currency":1,"price_change_percentage_24h_in_currency":2,"price_change_percentage_7d_in_currency":3,"market_cap":1000,"total_volume":100000}
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"gap.db"; started=datetime(2026,1,1,tzinfo=timezone.utc)
            save_market_internals(path,legacy_run_id=1,coingecko=[market],binance=[],hyperliquid=[],captured_at=started,require_extreme_universe=False)
            result=save_market_internals(path,legacy_run_id=2,coingecko=[market],binance=[],hyperliquid=[],captured_at=started+timedelta(hours=10),require_extreme_universe=False)
        self.assertIsNone(result["features"]["breadthAcceleration6h"])


if __name__ == "__main__":
    unittest.main()

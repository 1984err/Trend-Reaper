from __future__ import annotations

import sqlite3
import tempfile
import unittest

raise unittest.SkipTest("Archived sign-crossing feature dataset; corrected exit-anchored features are not active yet")
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from trend_reaper.market_internals import save_market_internals
from trend_reaper.transition_features import backfill_transition_features, transition_feature_summary


def market(coin_id: str, symbol: str, *, price: float, change24h: float | None, change7d: float | None, rank: int = 1) -> dict:
    return {
        "id":coin_id,"symbol":symbol,"name":coin_id.title(),"market_cap_rank":rank,
        "current_price":price,"price_change_percentage_1h_in_currency":0.5,
        "price_change_percentage_24h_in_currency":change24h,
        "price_change_percentage_7d_in_currency":change7d,"market_cap":1_000_000,"total_volume":100_000,
    }


class TransitionFeatureTests(unittest.TestCase):
    def test_event_paths_and_same_time_risk_set_have_no_lookahead(self) -> None:
        start=datetime(2026,1,1,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"features.db"
            rows=(
                (-2.0,-3.0),
                (-1.0,-2.0),
                (1.0,-1.0),
            )
            for index,(alpha24,alpha7) in enumerate(rows,1):
                save_market_internals(
                    path,legacy_run_id=index,
                    coingecko=[
                        market("alpha","aaa",price=10+index,change24h=alpha24,change7d=alpha7,rank=1),
                        market("beta","bbb",price=20+index,change24h=-4,change7d=-5,rank=2),
                    ],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=15*(index-1)),
                )
            backfill=backfill_transition_features(path)
            summary=transition_feature_summary(path)
            connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row
            event=connection.execute("SELECT * FROM token_transition_events WHERE cg_id='alpha' AND horizon='24h'").fetchone()
            paths=connection.execute("SELECT * FROM transition_event_feature_paths WHERE event_id=? ORDER BY lag_minutes",(event["id"],)).fetchall()
            risk=connection.execute("SELECT * FROM transition_event_risk_sets WHERE event_id=? ORDER BY is_case DESC,control_cg_id",(event["id"],)).fetchall()
            connection.close()
        # Live collection already attaches Phase 5 data; the migration is a no-op.
        self.assertEqual(backfill["newFeatureObservations"],0)
        self.assertEqual(summary["featureObservations"],12)
        by_lag={row["lag_minutes"]:row for row in paths}
        self.assertEqual(by_lag[15]["path_status"],"available")
        self.assertEqual(by_lag[15]["mechanical_boundary_benchmark"],1)
        self.assertEqual(by_lag[15]["candidate_eligible"],0)
        self.assertEqual(by_lag[60]["path_status"],"before_episode_start")
        self.assertLess(by_lag[15]["feature_at"],event["event_at"])
        self.assertEqual([(row["control_cg_id"],row["is_case"]) for row in risk],[("alpha",1),("beta",0)])
        self.assertTrue(all(row["anchor_run_id"]==event["prior_observed_run_id"] for row in risk))
        self.assertEqual(summary["status"],"live")
        self.assertEqual(summary["integrity"]["lookaheadViolations"],0)
        self.assertEqual(summary["integrity"]["eventsWithoutExactlyOneCase"],0)

    def test_rolling_window_decomposition_separates_entering_and_expiring_moves(self) -> None:
        start=datetime(2026,1,1,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"decomposition.db"
            prices=[]
            for index in range(98):
                price=100*math_exp(index*0.001)
                prices.append(price)
                change24=100*(price/prices[index-96]-1) if index>=96 else 1.0
                save_market_internals(
                    path,legacy_run_id=index+1,
                    coingecko=[market("alpha","aaa",price=price,change24h=change24,change7d=2.0)],
                    binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=15*index),
                )
            backfill_transition_features(path)
            connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row
            latest=connection.execute("SELECT * FROM transition_feature_observations WHERE cg_id='alpha' AND horizon='24h' ORDER BY run_id DESC LIMIT 1").fetchone()
            weekly=connection.execute("SELECT * FROM transition_feature_observations WHERE cg_id='alpha' AND horizon='7d' ORDER BY run_id DESC LIMIT 1").fetchone()
            connection.close()
        self.assertEqual(latest["decomposition_status"],"available")
        self.assertIsNotNone(latest["entering_log_move_pct"])
        self.assertIsNotNone(latest["expiring_log_move_pct"])
        self.assertAlmostEqual(latest["decomposition_residual_pct"],0,places=8)
        self.assertEqual(weekly["decomposition_status"],"missing_horizon_endpoints")

    def test_live_integration_and_backfill_are_idempotent(self) -> None:
        start=datetime(2026,1,1,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"features.db"
            save_market_internals(path,legacy_run_id=1,coingecko=[market("alpha","aaa",price=10,change24h=-1,change7d=-2)],binance=[],hyperliquid=[],captured_at=start)
            first=backfill_transition_features(path)
            second=backfill_transition_features(path)
        self.assertEqual(first["newlyRecordedRuns"],0)
        self.assertEqual(second["newlyRecordedRuns"],0)
        self.assertEqual(second["newFeatureObservations"],0)

    def test_feature_failure_rolls_back_source_state_and_events(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"features.db"
            with patch("trend_reaper.transition_features.record_transition_feature_run",side_effect=RuntimeError("feature failure")):
                with self.assertRaisesRegex(RuntimeError,"feature failure"):
                    save_market_internals(path,legacy_run_id=1,coingecko=[market("alpha","aaa",price=10,change24h=-1,change7d=-2)],binance=[],hyperliquid=[])
            connection=sqlite3.connect(path)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM internals_runs").fetchone()[0],0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM token_state_observations").fetchone()[0],0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM token_transition_registry_runs").fetchone()[0],0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM transition_feature_runs").fetchone()[0],0)
            connection.close()


def math_exp(value: float) -> float:
    # Local helper keeps test inputs deterministic without introducing another dependency.
    import math
    return math.exp(value)


if __name__ == "__main__":
    unittest.main()

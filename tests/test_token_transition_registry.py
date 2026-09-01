from __future__ import annotations

import sqlite3
import tempfile
import unittest

raise unittest.SkipTest("Archived sign-crossing event registry; active coverage is in test_extreme_turning_points.py")
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from trend_reaper.market_internals import CALCULATION_VERSION, SCHEMA as INTERNALS_SCHEMA, save_market_internals
from trend_reaper.token_state_history import backfill_token_state_history
from trend_reaper.token_transition_registry import backfill_transition_registry, transition_registry_summary


def market(coin_id: str, symbol: str, *, change24h: float | None, change7d: float | None, rank: int = 1) -> dict:
    return {
        "id":coin_id,"symbol":symbol,"name":coin_id.title(),"market_cap_rank":rank,
        "current_price":10,"price_change_percentage_1h_in_currency":0.5,
        "price_change_percentage_24h_in_currency":change24h,
        "price_change_percentage_7d_in_currency":change7d,"market_cap":1_000_000,"total_volume":100_000,
    }


class TokenTransitionRegistryTests(unittest.TestCase):
    def test_direct_transition_is_horizon_specific_and_opens_reverse_episode(self) -> None:
        start=datetime(2026,1,1,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"events.db"
            save_market_internals(path,legacy_run_id=1,coingecko=[market("alpha","aaa",change24h=-2,change7d=3)],binance=[],hyperliquid=[],captured_at=start)
            result=save_market_internals(path,legacy_run_id=2,coingecko=[market("alpha","aaa",change24h=1,change7d=2)],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=15))
            connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row
            events=connection.execute("SELECT * FROM token_transition_events ORDER BY id").fetchall()
            open_rows=connection.execute("SELECT horizon,direction,start_run_id FROM token_transition_episodes WHERE status='open' ORDER BY horizon").fetchall()
            connection.close()
        self.assertEqual(result["tokenTransitions"]["events"],1)
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]["horizon"],"24h")
        self.assertEqual(events[0]["direction"],"loser_to_winner")
        self.assertEqual(events[0]["boundary_path"],"direct_sign_flip")
        self.assertAlmostEqual(events[0]["observed_exposure_minutes"],15)
        self.assertEqual([(row["horizon"],row["direction"],row["start_run_id"]) for row in open_rows],[("24h","winner_to_loser",2),("7d","winner_to_loser",1)])

    def test_unchanged_does_not_complete_or_restart_directional_episode(self) -> None:
        start=datetime(2026,1,1,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"events.db"
            save_market_internals(path,legacy_run_id=1,coingecko=[market("alpha","aaa",change24h=-2,change7d=-2)],binance=[],hyperliquid=[],captured_at=start)
            save_market_internals(path,legacy_run_id=2,coingecko=[market("alpha","aaa",change24h=0,change7d=-1)],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=15))
            save_market_internals(path,legacy_run_id=3,coingecko=[market("alpha","aaa",change24h=1,change7d=-1)],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=30))
            connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row
            event=connection.execute("SELECT * FROM token_transition_events WHERE horizon='24h'").fetchone()
            connection.close()
        self.assertEqual(event["boundary_path"],"via_unchanged")
        self.assertEqual(event["prior_observed_state"],"unchanged")
        self.assertEqual(event["unchanged_observation_count"],1)
        self.assertEqual(event["observed_snapshot_count"],3)
        self.assertAlmostEqual(event["observed_exposure_minutes"],30)

    def test_provider_gap_censors_instead_of_inventing_crossing(self) -> None:
        start=datetime(2026,1,1,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"events.db"
            save_market_internals(path,legacy_run_id=1,coingecko=[market("alpha","aaa",change24h=-2,change7d=-2)],binance=[],hyperliquid=[],captured_at=start)
            save_market_internals(path,legacy_run_id=2,coingecko=[market("alpha","aaa",change24h=1,change7d=1)],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=60))
            connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row
            event_count=connection.execute("SELECT COUNT(*) FROM token_transition_events").fetchone()[0]
            censored=connection.execute("SELECT horizon,censor_reason,observed_exposure_minutes FROM token_transition_episodes WHERE status='censored' ORDER BY horizon").fetchall()
            opens=connection.execute("SELECT direction,COUNT(*) FROM token_transition_episodes WHERE status='open' GROUP BY direction").fetchall()
            connection.close()
        self.assertEqual(event_count,0)
        self.assertEqual([(row["horizon"],row["censor_reason"]) for row in censored],[("24h","provider_gap"),("7d","provider_gap")])
        self.assertTrue(all(row["observed_exposure_minutes"]==0 for row in censored))
        self.assertEqual([(row[0],row[1]) for row in opens],[("winner_to_loser",2)])

    def test_universe_exit_and_reentry_cannot_create_transition(self) -> None:
        start=datetime(2026,1,1,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"events.db"
            save_market_internals(path,legacy_run_id=1,coingecko=[market("alpha","aaa",change24h=-2,change7d=-2)],binance=[],hyperliquid=[],captured_at=start)
            save_market_internals(path,legacy_run_id=2,coingecko=[market("beta","bbb",change24h=1,change7d=1)],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=15))
            save_market_internals(path,legacy_run_id=3,coingecko=[market("alpha","aaa",change24h=1,change7d=1)],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=30))
            connection=sqlite3.connect(path)
            alpha_events=connection.execute("SELECT COUNT(*) FROM token_transition_events WHERE cg_id='alpha'").fetchone()[0]
            alpha_censors=connection.execute("SELECT COUNT(*) FROM token_transition_episodes WHERE cg_id='alpha' AND status='censored' AND censor_reason='universe_exit'").fetchone()[0]
            connection.close()
        self.assertEqual(alpha_events,0)
        self.assertEqual(alpha_censors,2)

    def test_backfill_preserves_historical_and_prospective_event_classes(self) -> None:
        start=datetime(2026,1,1,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"events.db"
            connection=sqlite3.connect(path); connection.executescript(INTERNALS_SCHEMA)
            for run_id,minutes,change in ((1,0,-2.0),(2,15,1.0)):
                captured=(start+timedelta(minutes=minutes)).isoformat()
                connection.execute("INSERT INTO internals_runs(id,legacy_run_id,captured_at,coingecko_count,universe_count,binance_count,hyperliquid_count,calculation_version) VALUES(?,?,?,?,?,?,?,?)",(run_id,run_id,captured,1,1,0,0,CALCULATION_VERSION))
                connection.execute("INSERT INTO internals_assets(run_id,captured_at,universe_rank,cg_id,symbol,name,market_cap_rank,price,change_1h,change_24h,change_7d,market_cap,cg_volume) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(run_id,captured,1,"alpha","AAA","Alpha",1,10,.5,change,change,1_000_000,100_000))
            connection.commit(); connection.close()
            state_backfill=backfill_token_state_history(path)
            first=backfill_transition_registry(path)
            second=backfill_transition_registry(path)
            save_market_internals(path,legacy_run_id=3,coingecko=[market("alpha","aaa",change24h=-1,change7d=-1)],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=30))
            save_market_internals(path,legacy_run_id=4,coingecko=[market("alpha","aaa",change24h=1,change7d=1)],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=45))
            summary=transition_registry_summary(path)
            connection=sqlite3.connect(path)
            classes=dict(connection.execute("SELECT evidence_class,COUNT(*) FROM token_transition_events GROUP BY evidence_class"))
            boundary_censors=connection.execute("SELECT COUNT(*) FROM token_transition_episodes WHERE censor_reason='contract_boundary'").fetchone()[0]
            connection.close()
        self.assertEqual(state_backfill["prospectiveStartRunId"],3)
        self.assertEqual(first["newEvents"],2)
        self.assertEqual(second["newlyRecordedRuns"],0)
        self.assertEqual(classes,{"historical_reconstruction":2,"prospective":2})
        self.assertEqual(boundary_censors,2)
        self.assertEqual(summary["status"],"live")
        self.assertEqual(summary["integrity"]["invalidLiteralEvents"],0)

    def test_registry_failure_rolls_back_source_state_and_events(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"events.db"
            with patch("trend_reaper.token_transition_registry.record_transition_run",side_effect=RuntimeError("registry failure")):
                with self.assertRaisesRegex(RuntimeError,"registry failure"):
                    save_market_internals(path,legacy_run_id=1,coingecko=[market("alpha","aaa",change24h=-2,change7d=1)],binance=[],hyperliquid=[])
            connection=sqlite3.connect(path)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM internals_runs").fetchone()[0],0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM token_state_observations").fetchone()[0],0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM token_transition_registry_runs").fetchone()[0],0)
            connection.close()


if __name__ == "__main__":
    unittest.main()

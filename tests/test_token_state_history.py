from __future__ import annotations

import sqlite3
import tempfile
import unittest

raise unittest.SkipTest("Archived sign-column state study; active coverage is in test_extreme_turning_points.py")
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from trend_reaper.market_internals import CALCULATION_VERSION, SCHEMA as INTERNALS_SCHEMA, save_market_internals
from trend_reaper.token_state_history import (
    ACTIVE_CONTRACT_VERSION,
    backfill_token_state_history,
    token_state_history_summary,
)


def market(coin_id: str, symbol: str, *, change24h: float | None, change7d: float | None, rank: int = 1) -> dict:
    return {
        "id": coin_id,
        "symbol": symbol,
        "name": coin_id.title(),
        "market_cap_rank": rank,
        "current_price": 10,
        "price_change_percentage_1h_in_currency": 0.5,
        "price_change_percentage_24h_in_currency": change24h,
        "price_change_percentage_7d_in_currency": change7d,
        "market_cap": 1_000_000,
        "total_volume": 100_000,
    }


class TokenStateHistoryTests(unittest.TestCase):
    def test_source_run_rolls_back_when_state_ledger_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"states.db"
            with patch("trend_reaper.token_state_history.record_token_state_run",side_effect=RuntimeError("state failure")):
                with self.assertRaisesRegex(RuntimeError,"state failure"):
                    save_market_internals(path,legacy_run_id=1,coingecko=[market("alpha","aaa",change24h=-2,change7d=1)],binance=[],hyperliquid=[])
            connection=sqlite3.connect(path)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM internals_runs").fetchone()[0],0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM internals_assets").fetchone()[0],0)
            connection.close()

    def test_continuous_states_accumulate_observed_exposure(self) -> None:
        start=datetime(2026,1,1,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"states.db"
            first=save_market_internals(path,legacy_run_id=1,coingecko=[market("alpha","aaa",change24h=-2,change7d=1)],binance=[],hyperliquid=[],captured_at=start)
            second=save_market_internals(path,legacy_run_id=2,coingecko=[market("alpha","aaa",change24h=-1,change7d=2)],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=15))
            connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row
            row=connection.execute("SELECT * FROM token_state_observations WHERE run_id=? AND cg_id='alpha' AND horizon='24h'",(second["runId"],)).fetchone()
            connection.close()
        self.assertEqual(first["tokenState"]["observations"],2)
        self.assertEqual(row["column_state"],"loser")
        self.assertEqual(row["continuity_status"],"continued")
        self.assertEqual(row["observed_snapshot_count"],2)
        self.assertAlmostEqual(row["observed_exposure_minutes"],15)
        self.assertAlmostEqual(row["calendar_elapsed_minutes"],15)

    def test_state_change_remains_literal_after_phase_four_registration(self) -> None:
        start=datetime(2026,1,1,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"states.db"
            save_market_internals(path,legacy_run_id=1,coingecko=[market("alpha","aaa",change24h=-2,change7d=-3)],binance=[],hyperliquid=[],captured_at=start)
            result=save_market_internals(path,legacy_run_id=2,coingecko=[market("alpha","aaa",change24h=1,change7d=-2)],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=15))
            connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row
            row=connection.execute("SELECT * FROM token_state_observations WHERE run_id=? AND horizon='24h'",(result["runId"],)).fetchone()
            transition=connection.execute("SELECT direction,from_state,to_state FROM token_transition_events").fetchone()
            connection.close()
        self.assertEqual(row["prior_observed_state"],"loser")
        self.assertEqual(row["column_state"],"winner")
        self.assertEqual(row["continuity_status"],"state_changed")
        self.assertEqual(row["observed_snapshot_count"],1)
        self.assertEqual(tuple(transition),("loser_to_winner","loser","winner"))

    def test_missing_value_universe_exit_and_provider_gap_censor_state(self) -> None:
        start=datetime(2026,1,1,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"states.db"
            save_market_internals(path,legacy_run_id=1,coingecko=[market("alpha","aaa",change24h=-2,change7d=-3)],binance=[],hyperliquid=[],captured_at=start)
            missing=save_market_internals(path,legacy_run_id=2,coingecko=[market("alpha","aaa",change24h=None,change7d=-2)],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=15))
            save_market_internals(path,legacy_run_id=3,coingecko=[market("beta","bbb",change24h=1,change7d=2)],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=30))
            gap=save_market_internals(path,legacy_run_id=4,coingecko=[market("beta","bbb",change24h=2,change7d=3)],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=90))
            connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row
            missing_row=connection.execute("SELECT * FROM token_state_observations WHERE run_id=? AND horizon='24h'",(missing["runId"],)).fetchone()
            reasons={row[0]:row[1] for row in connection.execute("SELECT reason,COUNT(*) FROM token_state_censors GROUP BY reason")}
            gap_row=connection.execute("SELECT * FROM token_state_observations WHERE run_id=? AND horizon='24h'",(gap["runId"],)).fetchone()
            connection.close()
        self.assertEqual(missing_row["column_state"],"missing")
        self.assertEqual(missing_row["censor_reason"],"missing_value")
        self.assertEqual(reasons["missing_value"],1)
        self.assertEqual(reasons["universe_exit"],1)
        self.assertEqual(reasons["provider_gap"],2)
        self.assertEqual(gap_row["continuity_status"],"restarted_after_provider_gap")
        self.assertEqual(gap_row["observed_exposure_minutes"],0)

    def test_universe_reentry_retains_last_known_state_but_restarts_duration(self) -> None:
        start=datetime(2026,1,1,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"states.db"
            save_market_internals(path,legacy_run_id=1,coingecko=[market("alpha","aaa",change24h=-2,change7d=-3)],binance=[],hyperliquid=[],captured_at=start)
            save_market_internals(path,legacy_run_id=2,coingecko=[market("beta","bbb",change24h=1,change7d=2)],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=15))
            reentry=save_market_internals(path,legacy_run_id=3,coingecko=[market("alpha","aaa",change24h=-1,change7d=-2)],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=30))
            connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row
            row=connection.execute("SELECT * FROM token_state_observations WHERE run_id=? AND horizon='24h'",(reentry["runId"],)).fetchone()
            connection.close()
        self.assertEqual(row["prior_observed_state"],"loser")
        self.assertEqual(row["continuity_status"],"reentered_after_universe_exit")
        self.assertEqual(row["observed_snapshot_count"],1)
        self.assertEqual(row["observed_exposure_minutes"],0)

    def test_backfill_is_historical_and_first_new_run_is_prospective(self) -> None:
        start=datetime(2026,1,1,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"states.db"
            connection=sqlite3.connect(path)
            connection.executescript(INTERNALS_SCHEMA)
            for run_id,minutes,change in ((1,0,-2.0),(2,15,-1.0)):
                captured=(start+timedelta(minutes=minutes)).isoformat()
                connection.execute("INSERT INTO internals_runs(id,legacy_run_id,captured_at,coingecko_count,universe_count,binance_count,hyperliquid_count,calculation_version) VALUES(?,?,?,?,?,?,?,?)",(run_id,run_id,captured,1,1,0,0,CALCULATION_VERSION))
                connection.execute("INSERT INTO internals_assets(run_id,captured_at,universe_rank,cg_id,symbol,name,market_cap_rank,price,change_1h,change_24h,change_7d,market_cap,cg_volume) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(run_id,captured,1,"alpha","AAA","Alpha",1,10,.5,change,-3,1_000_000,100_000))
            connection.commit(); connection.close()
            backfill=backfill_token_state_history(path)
            new=save_market_internals(path,legacy_run_id=3,coingecko=[market("alpha","aaa",change24h=-.5,change7d=-2)],binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=30))
            summary=token_state_history_summary(path)
            connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row
            rows=connection.execute("SELECT run_id,evidence_class,continuity_status FROM token_state_observations WHERE cg_id='alpha' AND horizon='24h' ORDER BY run_id").fetchall()
            connection.close()
        self.assertEqual(backfill["prospectiveStartRunId"],3)
        self.assertEqual([row["evidence_class"] for row in rows],["historical_reconstruction","historical_reconstruction","prospective"])
        self.assertEqual(rows[-1]["continuity_status"],"started_at_contract_boundary")
        self.assertEqual(new["tokenState"]["evidenceClass"],"prospective")
        self.assertEqual(summary["status"],"live")
        self.assertEqual(summary["evidenceClasses"]["historical_reconstruction"]["runs"],2)
        self.assertEqual(summary["evidenceClasses"]["prospective"]["runs"],1)
        self.assertEqual(summary["contractVersion"],ACTIVE_CONTRACT_VERSION)


if __name__ == "__main__":
    unittest.main()

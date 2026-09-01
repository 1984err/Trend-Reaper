from __future__ import annotations

import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trend_reaper.extreme_turning_points import _memberships, extreme_research_summary, backfill_extreme_audit_infrastructure
from trend_reaper.market_internals import extreme_research_universe, save_market_internals


def markets(alpha_change: float, *, low_volume_rank: int | None = None) -> list[dict]:
    rows=[]
    for index in range(70):
        rank=index+1
        change=alpha_change if index==0 else float(index-35)
        rows.append({
            "id":"alpha" if index==0 else f"coin-{rank}",
            "symbol":"aaa" if index==0 else f"c{rank}",
            "name":"Alpha" if index==0 else f"Coin {rank}",
            "market_cap_rank":rank,"current_price":10+index,"market_cap":1_000_000/(rank+1),
            "total_volume":10_000 if low_volume_rank==rank else 100_000,
            "price_change_percentage_1h_in_currency":change/10,
            "price_change_percentage_24h_in_currency":change,
            "price_change_percentage_7d_in_currency":change,
        })
    return rows


class ExtremeTurningPointTests(unittest.TestCase):
    def test_return_ties_use_provider_rank_not_filtered_eligible_ordinal(self) -> None:
        rows=[]
        for index in range(62):
            rows.append({
                "cg_id":f"coin-{index}",
                "change_24h":float(index),
                "market_cap_rank":index+1,
                "universe_rank":index+1,
            })
        rows[31].update(change_24h=31.0,market_cap_rank=200,universe_rank=1)
        rows[32].update(change_24h=31.0,market_cap_rank=100,universe_rank=62)
        memberships=_memberships(rows,"change_24h")
        self.assertEqual(memberships["coin-32"][0],"winner")
        self.assertEqual(memberships["coin-31"][0],"middle")

    def test_universe_applies_rank_before_volume_and_keeps_asset_classes(self) -> None:
        rows=markets(-50,low_volume_rank=2)
        rows.append({"id":"outside","symbol":"out","name":"Outside","market_cap_rank":301,"current_price":1,"total_volume":1_000_000})
        selected=extreme_research_universe(rows)
        self.assertEqual(len(selected),69)
        self.assertNotIn("coin-2",{row["id"] for row in selected})
        self.assertNotIn("outside",{row["id"] for row in selected})

    def test_fixed_tails_exit_and_opposite_tail_confirmation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"extremes.db"
            start=datetime(2026,8,30,tzinfo=timezone.utc)
            first=save_market_internals(path,legacy_run_id=1,coingecko=markets(-60),binance=[],hyperliquid=[],captured_at=start)
            second=save_market_internals(path,legacy_run_id=2,coingecko=markets(0),binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=15))
            third=save_market_internals(path,legacy_run_id=3,coingecko=markets(60),binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=30))
            summary=extreme_research_summary(path)
            connection=sqlite3.connect(path)
            rows=connection.execute("SELECT horizon,status,origin_side,exit_membership,outcome_membership FROM extreme_turning_attempts WHERE cg_id='alpha' ORDER BY horizon").fetchall()
            ledger=connection.execute("SELECT membership,price,source_payload_json FROM extreme_feature_ledger WHERE cg_id='alpha' AND run_id=? AND horizon='24h'",(third["runId"],)).fetchone()
            connection.close()
        self.assertEqual(first["extremeResearch"]["counts"]["loser_24h"],30)
        self.assertEqual(second["extremeResearch"]["turningPointExits"],2)
        self.assertEqual(third["extremeResearch"]["confirmedReversals"],2)
        self.assertEqual(summary["latestCounts"]["winner_24h"],30)
        self.assertEqual(rows,[("24h","confirmed","loser","middle","winner"),("7d","confirmed","loser","middle","winner")])
        self.assertEqual(ledger[0],"winner")
        self.assertEqual(ledger[1],10)
        self.assertIn('"coingecko"',ledger[2])

    def test_direct_tail_jump_confirms_immediately_and_freezes_pre_exit_controls(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"direct.db"; start=datetime(2026,8,30,tzinfo=timezone.utc)
            save_market_internals(path,legacy_run_id=1,coingecko=markets(-60),binance=[],hyperliquid=[],captured_at=start)
            result=save_market_internals(path,legacy_run_id=2,coingecko=markets(60),binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=15))
            summary=extreme_research_summary(path)
            connection=sqlite3.connect(path)
            attempt=connection.execute("SELECT status,exit_membership,outcome_run_id,exit_run_id,elapsed_minutes,exit_eligible_ordinal,exit_provider_market_cap_rank FROM extreme_turning_attempts WHERE cg_id='alpha' AND horizon='24h'").fetchone()
            risk=connection.execute("SELECT COUNT(*),SUM(is_case),MIN(anchor_run_id),MAX(candidate_exit_run_id),SUM(eligible_ordinal IS NULL),SUM(provider_market_cap_rank IS NULL) FROM extreme_candidate_risk_sets WHERE attempt_id=(SELECT id FROM extreme_turning_attempts WHERE cg_id='alpha' AND horizon='24h')").fetchone()
            connection.close()
        self.assertEqual(result["extremeResearch"]["confirmedReversals"],2)
        self.assertEqual(attempt,("confirmed","winner",attempt[3],attempt[3],0.0,1,1))
        self.assertEqual(risk,(30,1,1,2,0,0))
        self.assertEqual(summary["rankLineageVersion"],"extreme-rank-lineage-v1")
        self.assertEqual(summary["tieBreakDefinition"][1],"provider_market_cap_rank_asc")
        self.assertEqual(summary["entityCounts"]["turningAttempts"]["total"],4)
        self.assertEqual(summary["entityCounts"]["frozenRiskSets"],4)
        self.assertEqual(summary["entityCounts"]["riskSetRows"],120)
        self.assertIn("episodes and attempts",summary["entityCounts"]["denominatorPolicy"])
        maturity=summary["inferenceMaturity"]
        self.assertEqual(maturity["maturityVersion"],"extreme-inference-maturity-v1")
        self.assertFalse(maturity["inferenceEnabled"])
        self.assertEqual(len(maturity["strata"]),4)
        loser_24h=next(row for row in maturity["strata"] if row["horizon"]=="24h" and row["originSide"]=="loser")
        self.assertEqual(loser_24h["matureAttemptDenominator"],1)
        self.assertEqual(loser_24h["attemptWeightedConfirmationRate"],1.0)
        self.assertGreater(len(loser_24h["blockers"]),0)
        readiness=summary["candidateFeatureReadiness"]
        self.assertEqual(readiness["featureReadinessVersion"],"extreme-candidate-feature-readiness-v1")
        self.assertEqual(readiness["status"],"audited")
        self.assertFalse(readiness["featureSelectionEnabled"])
        self.assertEqual(readiness["riskSetRows"],120)
        self.assertEqual(readiness["featureRows"],120)
        self.assertEqual(readiness["sourceRowsMissing"],0)
        self.assertTrue(readiness["populationRetained"])
        self.assertTrue(readiness["leakageSafe"])
        self.assertEqual(readiness["forbiddenOutcomeColumns"],[])
        paths=summary["preExitPaths"]
        self.assertEqual(paths["pathVersion"],"extreme-pre-exit-path-v1")
        self.assertEqual(paths["status"],"audited")
        self.assertFalse(paths["featureSelectionEnabled"])
        self.assertEqual(paths["expectedPaths"],480)
        self.assertEqual(paths["pathRows"],480)
        self.assertEqual(paths["matchedPaths"],0)
        self.assertEqual(paths["missingReasons"],{"before_episode_start":480})
        self.assertFalse(any(paths["violations"].values()))
        self.assertEqual(summary["ledgerAudit"]["status"],"passed")

    def test_audit_backfill_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"audit.db"; start=datetime(2026,8,30,tzinfo=timezone.utc)
            save_market_internals(path,legacy_run_id=1,coingecko=markets(-60),binance=[],hyperliquid=[],captured_at=start)
            save_market_internals(path,legacy_run_id=2,coingecko=markets(0),binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=15))
            first=backfill_extreme_audit_infrastructure(path); second=backfill_extreme_audit_infrastructure(path)
        self.assertEqual(first,{"attemptsMaterialized":0,"riskSetRows":0,"runsAudited":0,"censorReasonsReconciled":0})
        self.assertEqual(second,first)

    def test_return_to_origin_is_relapse_not_confirmation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"extremes.db"
            start=datetime(2026,8,30,tzinfo=timezone.utc)
            save_market_internals(path,legacy_run_id=1,coingecko=markets(-60),binance=[],hyperliquid=[],captured_at=start)
            save_market_internals(path,legacy_run_id=2,coingecko=markets(0),binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=15))
            result=save_market_internals(path,legacy_run_id=3,coingecko=markets(-60),binance=[],hyperliquid=[],captured_at=start+timedelta(minutes=30))
            summary=extreme_research_summary(path)
        self.assertEqual(result["extremeResearch"]["relapses"],2)
        self.assertEqual(summary["attemptStatuses"]["relapsed"],2)
        self.assertNotIn("confirmed",summary["attemptStatuses"])


if __name__ == "__main__":
    unittest.main()

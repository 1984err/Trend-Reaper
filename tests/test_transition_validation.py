from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from trend_reaper.research_archive import ACTIVE_CONTRACT_VERSION
from trend_reaper.transition_discovery import DISCOVERY_VERSION, _ensure_schema as ensure_discovery_schema
from trend_reaper.transition_features import FEATURE_CONTRACT_VERSION
from trend_reaper.transition_validation import (
    _evaluate_cohort,
    _fingerprint,
    install_or_refresh_transition_validation,
    transition_validation_summary,
)


def _scores(value: float = 0.10) -> list[dict[str, object]]:
    result = []
    for index in range(30):
        result.append({
            "blockAt": f"block-{index % 6}",
            "score": value,
            "caseCgId": f"asset-{index % 10}",
            "caseRank": 25 if index < 15 else 100,
        })
    return result


class TransitionValidationTests(unittest.TestCase):
    def test_candidate_fingerprint_is_exact_and_deterministic(self) -> None:
        snapshot = {"candidate_id": "a", "lag_minutes": 60, "discovery_score": 0.1}
        self.assertEqual(_fingerprint(snapshot), _fingerprint(dict(reversed(list(snapshot.items())))))
        changed = dict(snapshot, lag_minutes=360)
        self.assertNotEqual(_fingerprint(snapshot), _fingerprint(changed))

    def test_complete_stable_cohort_passes_frozen_requirements(self) -> None:
        result = _evaluate_cohort(_scores(), eligible_events=30, expected_sign=1, adjusted_alpha=0.05)
        self.assertEqual(result["status"], "passed")
        self.assertTrue(result["directionStable"])
        self.assertAlmostEqual(result["p"], 2 / 64)

    def test_underpowered_or_wrong_direction_cohort_cannot_pass(self) -> None:
        collecting = _evaluate_cohort(_scores()[:20], eligible_events=20, expected_sign=1, adjusted_alpha=0.05)
        rejected = _evaluate_cohort(_scores(-0.10), eligible_events=30, expected_sign=1, adjusted_alpha=0.05)
        self.assertEqual(collecting["status"], "collecting")
        self.assertEqual(rejected["status"], "rejected")

    def test_gate_stays_sealed_and_stores_no_scores_without_candidate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "research.db"
            connection = sqlite3.connect(database)
            connection.row_factory = sqlite3.Row
            connection.execute(
                """CREATE TABLE transition_feature_runs(
                contract_version TEXT, feature_contract_version TEXT, evidence_class TEXT,
                run_id INTEGER, captured_at TEXT, state_observations INTEGER,
                feature_observations INTEGER, events_processed INTEGER, path_rows INTEGER,
                risk_set_rows INTEGER, PRIMARY KEY(contract_version,run_id))"""
            )
            connection.execute(
                """CREATE TABLE token_transition_events(
                contract_version TEXT, id INTEGER, event_at TEXT,
                PRIMARY KEY(contract_version,id))"""
            )
            ensure_discovery_schema(connection)
            connection.execute(
                "INSERT INTO transition_feature_runs VALUES(?,?,?,?,?,?,?,?,?,?)",
                (ACTIVE_CONTRACT_VERSION, FEATURE_CONTRACT_VERSION, "historical_reconstruction", 1,
                 "2026-01-01T00:00:00+00:00", 1, 1, 0, 0, 0),
            )
            connection.execute(
                """INSERT INTO transition_discovery_contracts(
                contract_version,discovery_version,feature_contract_version,built_at,
                source_latest_run_id,method_json,feature_specs_json,metric_integrity_status,status)
                VALUES(?,?,?,?,?,?,?,?,?)""",
                (ACTIVE_CONTRACT_VERSION, DISCOVERY_VERSION, FEATURE_CONTRACT_VERSION,
                 "2026-01-01T00:00:00+00:00", 1, json.dumps({}), json.dumps([]), "passed", "live"),
            )
            connection.commit()
            connection.close()

            installed = install_or_refresh_transition_validation(database)
            summary = transition_validation_summary(database)
            self.assertEqual(installed["status"], "sealed_waiting_for_phase6")
            self.assertEqual(summary["frozenCandidates"], 0)
            self.assertFalse(summary["holdoutOpened"])
            self.assertFalse(summary["prospectiveUsed"])
            self.assertTrue(summary["integrity"]["sealedWithoutCandidate"])


if __name__ == "__main__":
    unittest.main()

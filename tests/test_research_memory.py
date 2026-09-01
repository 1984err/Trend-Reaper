from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from trend_reaper.research_archive import ACTIVE_CONTRACT_VERSION, LEGACY_CONTRACT_VERSION
from trend_reaper.research_memory import _connect, _unique_matured_episodes, memory_summary, save_review, set_decision


class ResearchMemoryTests(unittest.TestCase):
    def test_fresh_review_is_not_immediately_marked_worthwhile(self) -> None:
        trend={
            "status":"live",
            "latest":{"state":"contraction"},
            "research":{
                "blockers":[],
                "activeTransitionResearch":{"status":"collecting_ranked_extreme_transitions"},
            },
            "outlook":{"candidatePatterns":[]},
        }
        evidence={
            "packetSchema":12,
            "dashboardGeneratedAt":"2026-01-01T00:00:00+00:00",
            "activeStudy":{
                "status":"collecting_ranked_extreme_transitions",
                "blockers":[],
                "outlook":{"candidatePatterns":[]},
            },
        }
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"memory.db"
            save_review(path,evidence=evidence,report="Review",memory={})
            summary=memory_summary(path,trend)
        self.assertFalse(summary["reviewWorthwhile"])
        self.assertEqual(summary["reviewReasons"],[])

    def test_shared_candidate_outcomes_count_as_one_episode(self) -> None:
        shared="2026-01-01T00:00:00+00:00"
        trend={"outlook":{"candidatePatterns":[
            {"prospective":{"matured":1,"maturedEpisodeTimes":[shared]}},
            {"prospective":{"matured":1,"maturedEpisodeTimes":[shared]}},
            {"prospective":{"matured":2,"maturedEpisodeTimes":[shared,"2026-01-02T00:00:00+00:00"]}},
        ]}}
        self.assertEqual(_unique_matured_episodes(trend),2)

    def test_legacy_candidate_counts_use_conservative_maximum(self) -> None:
        trend={"outlook":{"candidatePatterns":[
            {"prospective":{"matured":4}},
            {"prospective":{"matured":4}},
        ]}}
        self.assertEqual(_unique_matured_episodes(trend),4)

    def test_overlapping_horizons_are_not_added(self) -> None:
        trend={"outlook":{"prospective":[
            {"horizon":12,"matured":5},
            {"horizon":24,"matured":3},
            {"horizon":48,"matured":1},
        ],"candidatePatterns":[{"prospective":{"matured":20}}]}}
        self.assertEqual(_unique_matured_episodes(trend),5)

    def test_recommendation_becomes_a_durable_lesson(self) -> None:
        trend={"latest":{"state":"cooling"},"research":{"blockers":[]},"outlook":{"candidatePatterns":[{"id":"candidate:1","status":"forward_candidate","prospective":{"matured":20,"pending":0,"hitRate":.65,"averageReturn":.01}}]}}
        evidence={"packetSchema":3,"dashboardGeneratedAt":"2026-01-01T00:00:00+00:00","currentRegime":{"latest":{"state":"cooling"}},"researchStatus":{"blockers":[],"outlook":trend["outlook"]}}
        structured={"recommendations":[{"title":"Track candidate","hypothesis":"The candidate persists.","test":"Measure 20 episodes.","falsifier":"Hit rate below 50%.","linkedCandidateId":"candidate:1","priority":"high"}]}
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"memory.db"
            saved=save_review(path,evidence=evidence,report="Review",memory=structured)
            summary=memory_summary(path,trend)
            recommendation=summary["recommendations"][0]
            self.assertEqual(recommendation["status"],"proposed")
            set_decision(path,recommendation["id"],"accept")
            summary=memory_summary(path,trend)
            self.assertEqual(summary["recommendations"][0]["status"],"supported")
            self.assertEqual(len(summary["lessons"]),1)
            self.assertEqual(saved["recommendationsSaved"],1)

    def test_multi_candidate_stability_requires_every_member(self) -> None:
        candidates=[
            {"id":"concentration:wide","status":"forward_candidate","prospective":{"matured":10,"pending":0,"hitRate":.7,"averageReturn":.01,"positiveRateLift":.1}},
            {"id":"concentration:tight","status":"forward_candidate","prospective":{"matured":10,"pending":0,"hitRate":.6,"averageReturn":.004,"positiveRateLift":.03}},
        ]
        trend={"latest":{"state":"cooling"},"research":{"blockers":[]},"outlook":{"candidatePatterns":candidates}}
        evidence={"packetSchema":3,"dashboardGeneratedAt":"2026-01-01T00:00:00+00:00","currentRegime":{"latest":{"state":"cooling"}},"researchStatus":{"blockers":[],"outlook":trend["outlook"]}}
        structured={"recommendations":[{"title":"Concentration stability","hypothesis":"Both thresholds persist.","test":"Measure ten episodes each.","falsifier":"Either threshold has no lift.","linkedCandidateIds":["concentration:wide","concentration:tight"],"minimumMatured":10,"priority":"high"}]}
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"memory.db"
            save_review(path,evidence=evidence,report="Review",memory=structured)
            item=memory_summary(path,trend)["recommendations"][0]
            set_decision(path,item["id"],"accept")
            item=memory_summary(path,trend)["recommendations"][0]
            self.assertEqual(item["status"],"supported")
            self.assertEqual(len(item["outcome"]["members"]),2)
            self.assertEqual(item["outcome"]["matured"],10)

    def test_malformed_candidate_id_cannot_bind_outcome_tracker(self) -> None:
        trend={"outlook":{"candidatePatterns":[{"id":"valid:1","prospective":{"matured":0}}]}}
        evidence={"packetSchema":4,"dashboardGeneratedAt":"2026-01-01T00:00:00+00:00","currentRegime":{"latest":{"state":"mixed"}},"researchStatus":{"blockers":[],"outlook":trend["outlook"]}}
        structured={"recommendations":[{"title":"Method test","hypothesis":"Compare two signals.","test":"Measure them.","falsifier":"No difference.","linkedCandidateIds":["valid:1","model-typo"],"minimumMatured":20}]}
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"memory.db"
            save_review(path,evidence=evidence,report="Review",memory=structured)
            item=memory_summary(path)["recommendations"][0]
        self.assertIsNone(item["linked_candidate_id"])
        self.assertIsNone(item["linked_candidate_ids_json"])

    def test_legacy_memory_is_preserved_but_excluded_from_active_summary(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"memory.db"
            connection=_connect(path)
            connection.execute("INSERT INTO research_reviews(generated_at,evidence_hash,regime,report,metadata_json,contract_version) VALUES('2026-01-01','hash','cooling','legacy report','{}',?)",(LEGACY_CONTRACT_VERSION,))
            connection.commit(); connection.close()
            summary=memory_summary(path,contract_version=ACTIVE_CONTRACT_VERSION)
            self.assertEqual(summary["reviews"],[])
            self.assertEqual(summary["archivedCounts"]["reviews"],1)
            self.assertEqual(summary["contractVersion"],ACTIVE_CONTRACT_VERSION)


if __name__ == "__main__":
    unittest.main()

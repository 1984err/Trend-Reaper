from __future__ import annotations

import unittest
from pathlib import Path

from trend_reaper.research_archive import ACTIVE_CONTRACT_VERSION, archive_summary, load_legacy_research_archive


class ResearchArchiveTests(unittest.TestCase):
    def test_archive_is_read_only_and_excluded_from_active_surfaces(self) -> None:
        root = Path(__file__).resolve().parents[1]
        archive = load_legacy_research_archive(root)
        self.assertEqual(archive["activeContractVersion"], ACTIVE_CONTRACT_VERSION)
        self.assertFalse(archive["policy"]["computeInLiveCollector"])
        self.assertFalse(archive["policy"]["includeInActiveDashboardInterpretation"])
        self.assertFalse(archive["policy"]["includeInHermesEvidence"])
        self.assertFalse(archive["policy"]["deleteSourceOrHistoricalRecords"])
        self.assertGreaterEqual(archive_summary(root)["studyCount"], 5)


if __name__ == "__main__":
    unittest.main()

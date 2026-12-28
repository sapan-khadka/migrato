"""Regression checks for the offline planning comparison."""

import copy
import json
import unittest

from benchmarks.compare_planning_v1 import (
    ROOT,
    build_report,
    reference_sources,
    score_recorded,
)


class PlanningReplayTests(unittest.TestCase):
    def setUp(self):
        self.reference = json.loads(
            (ROOT / "examples/parking/plans/manual_v1.json").read_text()
        )
        self.archive = json.loads(
            (ROOT / "examples/parking/demo_evidence/revised.json").read_text()
        )
        self.expected = reference_sources(self.reference)

    def test_recomputed_results(self):
        report = build_report()
        self.assertEqual(report["expected_tables"], 5)
        self.assertEqual(report["expected_fields"], 30)
        baseline = report["traditional"]
        self.assertEqual(baseline["top1_correct_tables"], 4)
        self.assertEqual(baseline["top3_correct_tables"], 5)
        self.assertEqual(baseline["primary_source_top1_correct"], 21)
        self.assertEqual(baseline["primary_source_in_top3_tables_and_columns"], 28)
        self.assertIsNone(baseline["fully_semantic_correct"])
        self.assertEqual(report["recorded_ai_initial"]["fully_semantic_correct"], 18)
        self.assertEqual(report["recorded_ai_revised"]["fully_semantic_correct"], 30)
        self.assertEqual(report["recorded_ai_initial"]["primary_source_correct"], 30)
        self.assertEqual(report["recorded_ai_revised"]["primary_source_correct"], 30)

    def test_historical_cost_is_not_end_to_end_cost(self):
        report = build_report()
        self.assertEqual(report["historical_pair"]["reported_total_tokens"], 18380)
        self.assertEqual(
            report["historical_pair"]["reported_provider_elapsed_seconds"], 25.8079
        )
        self.assertIsNone(report["historical_pair"]["total_cost"])
        self.assertIsNone(report["historical_pair"]["human_review_seconds"])
        self.assertEqual(report["live_api_requests"], 0)
        self.assertEqual(report["destination_writes"], 0)

    def test_correct_primary_source_does_not_imply_semantic_correctness(self):
        self.archive["proposal"]["suggestions"][0]["operation"] = "copy"
        result = score_recorded(self.archive, self.reference, self.expected, "revised")
        self.assertEqual(result["primary_source_correct"], 30)
        self.assertEqual(result["fully_semantic_correct"], 29)

    def test_duplicate_suggestion_rejected(self):
        suggestions = self.archive["proposal"]["suggestions"]
        suggestions.append(copy.deepcopy(suggestions[0]))
        with self.assertRaises(ValueError):
            score_recorded(self.archive, self.reference, self.expected, "revised")

    def test_archived_evaluation_is_not_trusted(self):
        self.archive["evaluation"]["fully_correct_fields"] = 0
        result = score_recorded(self.archive, self.reference, self.expected, "revised")
        self.assertEqual(result["fully_semantic_correct"], 30)

    def test_reject_authorized_archive(self):
        self.archive["migration_execution_authorized"] = True
        with self.assertRaises(ValueError):
            score_recorded(self.archive, self.reference, self.expected, "revised")

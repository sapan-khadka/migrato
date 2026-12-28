"""Local measured-review packet and capture contract, no database or provider."""

import copy
import unittest
from types import SimpleNamespace

from benchmarks.experiment_runner_v1 import create_session
from benchmarks.review_session_v1 import (
    VERSION,
    coverage,
    render_page,
    review_packet,
    verify_receipt,
)
from benchmarks.scenarios_v1 import digest

MATRIX = "test-matrix"


class ReviewSessionTests(unittest.TestCase):
    def setUp(self):
        self.evidence = {
            "synthetic": True,
            "scenario": "parking_alias_v1",
            "source": {"tables": [{"name": "source", "columns": [{"name": "x"}]}]},
            "target": {
                "tables": [
                    {"name": "target", "columns": [{"name": "a"}, {"name": "b"}]}
                ]
            },
            "approved_business_requirements": {
                "text": "</script><script>test</script>"
            },
        }
        self.scenario = SimpleNamespace(
            name="parking_alias_v1",
            evidence=self.evidence,
            source_snapshot_sha256="test-snapshot",
        )
        self.session, self.review = create_session(
            self.scenario, "A", "smoke-example", matrix_sha256=MATRIX
        )
        self.packet = review_packet(
            self.scenario, self.session, self.evidence, MATRIX, "smoke"
        )
        self.receipt = {
            "version": VERSION,
            "packet_sha256": self.packet["packet_sha256"],
            "review": {
                **copy.deepcopy(self.review),
                "status": "aborted",
                "confirmed": True,
                "reviewer": "reviewer-01",
                "abort_reason": "Development smoke.",
                "human_active_seconds": 1.5,
                "human_interventions": 0,
            },
            "measurement": {
                "method": "visible_running_monotonic_browser_v1",
                "visible_review_ms": 1500,
                "structural_edit_events": 0,
                "field_confirmation_events": 0,
                "question_resolution_events": 0,
                "coverage_acknowledged": False,
                "resolution_notes": [],
                "started_at_utc": "2026-01-01T12:00:00+00:00",
                "finished_at_utc": "2026-01-01T12:00:02+00:00",
                "pause_events": 0,
            },
        }

    def verify(self):
        return verify_receipt(self.scenario, self.session, self.packet, self.receipt)

    def test_valid_aborted_receipt(self):
        self.assertEqual(self.verify()["status"], "aborted")
        self.assertFalse(self.verify()["migration_execution_authorized"])

    def test_packet_contains_only_review_and_evidence(self):
        self.assertEqual(self.packet["template"], self.review)
        self.assertEqual(self.packet["evidence"], self.evidence)
        self.assertNotIn("source_rows", self.packet)
        self.assertNotIn("reference_plan", self.packet)
        self.assertEqual(
            self.packet["packet_sha256"],
            digest({k: v for k, v in self.packet.items() if k != "packet_sha256"}),
        )
        html = render_page(self.packet)
        self.assertIn("connect-src 'none'", html)
        self.assertNotIn("</script><script>test</script>", html)
        self.assertIn(r"\u003c/script\u003e", html)
        self.assertNotIn("<!--PACKET-->", html)
        self.assertNotIn("<!--SCRIPT-->", html)

    def test_tampered_evidence_rejected(self):
        changed = copy.deepcopy(self.evidence)
        changed["scenario"] = "changed"
        with self.assertRaises(ValueError):
            review_packet(self.scenario, self.session, changed, MATRIX, "smoke")

    def test_smoke_cannot_be_relabelled_pilot(self):
        with self.assertRaises(ValueError):
            review_packet(self.scenario, self.session, self.evidence, MATRIX, "pilot")

    def test_wrong_packet_or_unauthorized_review(self):
        for key, value in (("packet_sha256", "wrong"), ("version", "wrong")):
            with self.subTest(key=key):
                old = self.receipt[key]
                self.receipt[key] = value
                with self.assertRaises(ValueError):
                    self.verify()
                self.receipt[key] = old
        self.receipt["review"]["migration_execution_authorized"] = True
        with self.assertRaises(ValueError):
            self.verify()

    def test_metric_mismatch_and_boolean_rejected(self):
        self.receipt["measurement"]["visible_review_ms"] = True
        with self.assertRaises(ValueError):
            self.verify()
        self.receipt["measurement"]["visible_review_ms"] = 1501
        with self.assertRaises(ValueError):
            self.verify()
        self.receipt["measurement"]["visible_review_ms"] = 1500
        self.receipt["review"]["human_interventions"] = 1
        with self.assertRaises(ValueError):
            self.verify()

    def test_wall_clock_and_confirmation_check(self):
        self.receipt["review"]["human_active_seconds"] = 60
        self.receipt["measurement"]["visible_review_ms"] = 60000
        with self.assertRaises(ValueError):
            self.verify()
        self.receipt["review"]["human_active_seconds"] = 1.5
        self.receipt["measurement"]["visible_review_ms"] = 1500
        self.receipt["review"]["draft"]["suggestions"][0]["needs_review"] = False
        with self.assertRaises(ValueError):
            self.verify()

    def test_field_coverage_retained(self):
        self.receipt["review"]["draft"]["suggestions"].pop()
        with self.assertRaises(ValueError):
            self.verify()

    def test_coverage_diagnostics(self):
        draft = copy.deepcopy(self.review["draft"])
        first = draft["suggestions"][0]
        draft["suggestions"] = [
            first,
            first,
            {**first, "target_column": "unexpected"},
        ]
        self.assertEqual(
            coverage(self.evidence, draft),
            {
                "missing": [["target", "b"]],
                "duplicates": [["target", "a"]],
                "unexpected": [["target", "unexpected"]],
            },
        )

    def test_questions_cannot_disappear_without_resolution(self):
        self.packet["template"]["draft"]["questions"] = ["Question"]
        with self.assertRaises(ValueError):
            self.verify()
        self.receipt["measurement"]["resolution_notes"] = [
            {"kind": "questions", "text": "Question", "resolution": "Evidence."}
        ]
        self.receipt["measurement"]["question_resolution_events"] = 1
        self.receipt["review"]["human_interventions"] = 1
        self.assertEqual(self.verify()["human_interventions"], 1)

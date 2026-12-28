"""Benchmark review, matched evidence and paired diagnostic intervention."""

import copy
import json
import tempfile
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend.migrato.ai.structured import StructuredDraft
from backend.migrato.conventional import column_input
from benchmarks.experiment_runner_v1 import (
    bounded_diagnostics,
    create_session,
    finalize_trial,
    prepare_repair,
)
from benchmarks.scenario_evaluation_v1 import translated_reference
from benchmarks.scenarios_v1 import build_scenario, digest

MATRIX = "matrix-test-binding"


def rows():
    now = datetime(2024, 1, 1)
    return {
        "tbl_prk_person": [
            {
                "prs_no": 9,
                "nm_full": "Test Person",
                "eml_addr": "test@example.test",
                "created_on": now,
            }
        ],
        "tbl_prk_veh": [
            {"veh_no": 7, "prs_ref": 9, "plate_txt": "M00000007", "plate_state": "MO"}
        ],
        "tbl_prk_vio": [
            {
                "vio_no": 3,
                "veh_ref": 7,
                "issued_on": now,
                "ass_amt": Decimal(25),
                "adj_amt": Decimal(0),
                "stat_cd": 1,
            }
        ],
        "tbl_prk_pmt": [
            {"pmt_no": 4, "vio_ref": 3, "pmt_amt": Decimal(25), "paid_on": now}
        ],
        "tbl_prk_permit": [
            {
                "permit_no": 2,
                "veh_ref": 7,
                "permit_kind": "STUDENT",
                "starts_on": date(2024, 1, 1),
                "exp_dt": date(2024, 6, 1),
            }
        ],
    }


def fixture_draft(scenario):
    # Test-only stand-in for an actual completed review, never planning evidence.
    suggestions = []
    for table in translated_reference(scenario)["tables"]:
        for field in table["fields"]:
            inputs = [
                column_input(item["column"], table["source_table"])
                if item["kind"] == "column"
                else {**item, "column": None}
                for item in field["inputs"]
            ]
            mapping = field.get("mapping")
            suggestions.append(
                {
                    "source_table": table["source_table"],
                    "target_table": table["target_table"],
                    "target_column": field["target_column"],
                    "operation": field["operation"],
                    "inputs": inputs,
                    "namespace": field.get("namespace"),
                    "part": field.get("part"),
                    "enum_entries": (
                        [
                            {"source_value": key, "target_value": value}
                            for key, value in mapping.items()
                        ]
                        if mapping is not None
                        else None
                    ),
                    "explanation": "Test-only resolved field.",
                    "needs_review": False,
                    "confidence": 0.0,
                }
            )
    return StructuredDraft.model_validate(
        {"suggestions": suggestions, "questions": [], "assumptions": []}
    ).model_dump(mode="json")


def reviewed(review, draft, *, seconds=10, interventions=1):
    review.update(
        confirmed=True,
        status="submitted",
        reviewer="test_operator",
        human_active_seconds=seconds,
        human_interventions=interventions,
        draft=copy.deepcopy(draft),
    )
    return review


class FakeProvider:
    """No network access; records exact payloads."""

    def __init__(self, draft=None, *, failing=False):
        self.responses = self
        self.draft = draft
        self.failing = failing
        self.calls = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        if self.failing:
            raise RuntimeError("SECRET provider error")
        return SimpleNamespace(
            model="mock-model",
            usage=SimpleNamespace(
                input_tokens=100, output_tokens=200, total_tokens=300
            ),
            output_parsed=StructuredDraft.model_validate(self.draft),
        )


def verification(passed):
    return {
        "passed": passed,
        "schema_errors": [],
        "constraint_errors": [],
        "record_verification": {
            "passed": passed,
            "errors": {} if passed else {"citations.original_fine_cents: mismatch": 1},
            "matched_records": 5 if passed else 4,
        },
        "financial_reconciliation": {
            "passed": passed,
            "expected_totals_cents": {"assessed": 2500},
            "differences_cents": {"assessed": 0 if passed else 100},
        },
        "failure": None,
        "destination_writes": 0,
        "live_api_requests": 0,
    }


class ExperimentRunnerTests(unittest.TestCase):
    def setUp(self):
        self.scenario = build_scenario("parking_decoys_v1", rows())
        self.draft = fixture_draft(self.scenario)

    def session(self, arm, **kwargs):
        return create_session(
            self.scenario, arm, "test-trial", matrix_sha256=MATRIX, **kwargs
        )

    def test_manual_blank_and_conventional_non_ai(self):
        a, a_review = self.session("A")
        b, b_review = self.session("B")
        self.assertEqual(a["evidence_sha256"], b["evidence_sha256"])
        self.assertEqual(len(a_review["draft"]["suggestions"]), 30)
        self.assertTrue(
            all(f["operation"] == "unknown" for f in a_review["draft"]["suggestions"])
        )
        self.assertTrue(
            all(f["needs_review"] for f in b_review["draft"]["suggestions"])
        )
        self.assertEqual(b["initial"]["provider"]["invocations_attempted"], 0)
        self.assertFalse(b_review["confirmed"])

    def test_review_and_execution_authorization_rejected(self):
        session, review = self.session("A")
        with self.assertRaises(ValueError):
            finalize_trial(self.scenario, session, review, matrix_sha256=MATRIX)
        reviewed(review, self.draft)
        review["migration_execution_authorized"] = True
        with self.assertRaises(ValueError):
            finalize_trial(self.scenario, session, review, matrix_sha256=MATRIX)
        review["migration_execution_authorized"] = False
        review["confirmed"] = 1
        with self.assertRaises(ValueError):
            finalize_trial(self.scenario, session, review, matrix_sha256=MATRIX)

    def test_stale_or_resigned_deterministic_draft_rejected(self):
        session, review = self.session("B")
        reviewed(review, self.draft)
        with self.assertRaises(ValueError):
            finalize_trial(self.scenario, session, review, matrix_sha256="changed")
        session["initial"]["draft"]["suggestions"][0]["operation"] = "unknown"
        session.pop("session_sha256")
        session["session_sha256"] = digest(session)
        review["session_sha256"] = session["session_sha256"]
        with self.assertRaises(ValueError):
            finalize_trial(self.scenario, session, review, matrix_sha256=MATRIX)

    def test_aborted_trial_retained_without_plan(self):
        session, review = self.session("A")
        review.update(
            status="aborted",
            confirmed=True,
            reviewer="test",
            abort_reason="Time limit.",
        )
        result = finalize_trial(self.scenario, session, review, matrix_sha256=MATRIX)
        self.assertEqual(result["status"], "aborted")
        self.assertIsNone(result["initial_semantic"])
        self.assertIsNone(result["final_semantic"])
        self.assertIsNone(result["compiled_plan"])
        self.assertIsNone(result["metrics"]["attributed_human_active_seconds"])

    def test_unresolved_submitted_review_is_counted_as_failed(self):
        session, review = self.session("B")
        reviewed(review, self.draft)
        review["draft"]["suggestions"][0]["needs_review"] = True
        result = finalize_trial(self.scenario, session, review, matrix_sha256=MATRIX)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["failure_stage"], "compilation")
        self.assertIsNone(result["plan_sha256"])

    def test_same_shared_compiler_and_actual_independent_evaluation(self):
        for arm, planner in (("A", "manual"), ("B", "traditional")):
            session, review = self.session(arm)
            reviewed(review, self.draft)
            result = finalize_trial(
                self.scenario, session, review, matrix_sha256=MATRIX
            )
            self.assertEqual(result["status"], "passed")
            self.assertEqual(result["compiled_plan"]["planner"], planner)
            self.assertEqual(result["final_semantic"]["fully_correct_fields"], 30)
            self.assertEqual(result["metrics"]["attributed_provider_invocations"], 0)
            self.assertEqual(
                result["verification"]["record_verification"]["matched_records"], 5
            )
            self.assertEqual(result["destination_writes"], 0)

    def test_one_initial_injected_provider_and_exact_common_evidence(self):
        provider = FakeProvider(self.draft)
        with tempfile.TemporaryDirectory() as directory:
            session, review = self.session(
                "C", client=provider, model="mock-model", attempt_dir=Path(directory)
            )
            self.assertEqual(len(provider.calls), 1)
            request = provider.calls[0]
            self.assertEqual(
                json.loads(request["input"]), {"evidence": self.scenario.evidence}
            )
            self.assertFalse(request["store"])
            self.assertTrue(
                all(f["needs_review"] for f in review["draft"]["suggestions"])
            )
            self.assertEqual(
                session["initial"]["provider"]["usage"]["total_tokens"], 300
            )
            with self.assertRaises(FileExistsError):
                self.session(
                    "C",
                    client=provider,
                    model="mock-model",
                    attempt_dir=Path(directory),
                )
            self.assertEqual(len(provider.calls), 1)

    def test_provider_failure_counted_and_not_retried(self):
        provider = FakeProvider(failing=True)
        with tempfile.TemporaryDirectory() as directory:
            session, review = self.session(
                "C", client=provider, model="mock-model", attempt_dir=Path(directory)
            )
            reviewed(review, self.draft)
            result = finalize_trial(
                self.scenario, session, review, matrix_sha256=MATRIX
            )
            self.assertEqual(result["failure_stage"], "provider")
            self.assertEqual(result["metrics"]["attributed_provider_invocations"], 1)
            self.assertIsNone(result["metrics"]["attributed_provider_usage"])
            self.assertIsNone(result["final_semantic"])
            self.assertNotIn("SECRET", json.dumps(result))
            with self.assertRaises(FileExistsError):
                self.session(
                    "C",
                    client=provider,
                    model="mock-model",
                    attempt_dir=Path(directory),
                )
            self.assertEqual(len(provider.calls), 1)

    def test_paired_repair_only_receives_sanitized_diagnostics_and_inherits_effort(
        self,
    ):
        provider = FakeProvider(self.draft)
        with tempfile.TemporaryDirectory() as directory:
            session, review = self.session(
                "C", client=provider, model="mock-model", attempt_dir=Path(directory)
            )
            reviewed(review, self.draft, seconds=10, interventions=2)
            review["draft"]["suggestions"][0]["explanation"] = "PRIVATE REVIEW NOTE"
            with patch(
                "benchmarks.experiment_runner_v1.evaluate_candidate",
                return_value=verification(False),
            ):
                result = finalize_trial(
                    self.scenario, session, review, matrix_sha256=MATRIX
                )
                returned = prepare_repair(
                    self.scenario,
                    session,
                    review,
                    result,
                    matrix_sha256=MATRIX,
                    client=provider,
                )
                self.assertEqual(returned["disposition"], "repair_draft")
                with self.assertRaises(FileExistsError):
                    prepare_repair(
                        self.scenario,
                        session,
                        review,
                        result,
                        matrix_sha256=MATRIX,
                        client=provider,
                    )
            self.assertEqual(len(provider.calls), 2)
            payload = json.loads(provider.calls[1]["input"])
            self.assertEqual(payload["evidence"], self.scenario.evidence)
            self.assertEqual(
                set(payload), {"evidence", "reviewed_proposal", "diagnostics"}
            )
            self.assertNotIn("PRIVATE REVIEW NOTE", provider.calls[1]["input"])
            self.assertNotIn("expected_totals_cents", provider.calls[1]["input"])
            self.assertNotIn("differences_cents", provider.calls[1]["input"])
            d_session, d_review = returned["session"], returned["review"]
            reviewed(d_review, self.draft, seconds=5, interventions=1)
            with patch(
                "benchmarks.experiment_runner_v1.evaluate_candidate",
                return_value=verification(True),
            ):
                final = finalize_trial(
                    self.scenario, d_session, d_review, matrix_sha256=MATRIX
                )
            self.assertEqual(final["status"], "passed")
            self.assertEqual(
                final["paired_parent_result_sha256"], result["result_sha256"]
            )
            self.assertEqual(final["metrics"]["provider_invocations_this_stage"], 1)
            self.assertEqual(final["metrics"]["attributed_provider_invocations"], 2)
            self.assertEqual(
                final["metrics"]["attributed_provider_usage"]["total_tokens"], 600
            )
            self.assertEqual(final["metrics"]["attributed_human_active_seconds"], 15)
            self.assertEqual(final["metrics"]["attributed_human_interventions"], 3)

    def test_passing_parent_needs_no_second_call(self):
        provider = FakeProvider(self.draft)
        with tempfile.TemporaryDirectory() as directory:
            session, review = self.session(
                "C", client=provider, model="mock-model", attempt_dir=Path(directory)
            )
            reviewed(review, self.draft)
            with patch(
                "benchmarks.experiment_runner_v1.evaluate_candidate",
                return_value=verification(True),
            ):
                result = finalize_trial(
                    self.scenario, session, review, matrix_sha256=MATRIX
                )
                branch = prepare_repair(
                    self.scenario,
                    session,
                    review,
                    result,
                    matrix_sha256=MATRIX,
                    client=provider,
                )
            self.assertEqual(branch["disposition"], "no_repair_needed")
            self.assertEqual(branch["provider_invocations_this_stage"], 0)
            self.assertEqual(len(provider.calls), 1)

    def test_diagnostics_keep_only_known_structural_labels(self):
        result = {
            "failure_stage": "compilation",
            "compilation_error": "Cannot compile target field: ('citations', 'citation_id'); secret-value",
        }
        safe = bounded_diagnostics(result, self.scenario.evidence["target"])
        self.assertEqual(
            safe[0]["target_fields"], [{"table": "citations", "column": "citation_id"}]
        )
        self.assertNotIn("secret-value", json.dumps(safe))

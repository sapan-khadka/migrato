"""Conventional planner and shared compiler regression checks."""

import copy
import json
import unittest
from pathlib import Path

from backend.migrato.conventional import (
    column_input,
    compile_review,
    create_packet,
    digest,
)
from backend.migrato.plan import MigrationPlan, plan_digest, validate_against_schemas
from benchmarks.evaluate_structured import evaluate

ROOT = Path(__file__).resolve().parents[2]
SCENARIO = "parking_clean_v1"


def read(path):
    return json.loads((ROOT / path).read_text())


class ConventionalPlanningTests(unittest.TestCase):
    def setUp(self):
        self.source = read("tests/fixtures/parking/legacypark.json")
        self.target = read("tests/fixtures/parking/parkflow.json")
        self.rules = read("examples/parking/clarifications/business_rules_v1.json")
        self.reference = read("examples/parking/plans/manual_v1.json")
        self.packet = create_packet(
            self.source, self.target, scenario=SCENARIO, clarifications=self.rules
        )

    def compile(self):
        return compile_review(
            self.packet,
            self.source,
            self.target,
            scenario=SCENARIO,
            clarifications=self.rules,
        )

    def resolve_with_reference_fixture(self):
        # Test-only simulated resolution; production planner never loads this file.
        # This is not a human benchmark or measured conventional accuracy.
        suggestions = self.packet["review"]["draft"]["suggestions"]
        by_key = {
            (item["target_table"], item["target_column"]): item for item in suggestions
        }
        for table in self.reference["tables"]:
            for field in table["fields"]:
                item = by_key[table["target_table"], field["target_column"]]
                inputs = []
                for value in field["inputs"]:
                    if value["kind"] == "column":
                        inputs.append(
                            column_input(value["column"], table["source_table"])
                        )
                    else:
                        inputs.append({**value, "column": None})
                entries = field.get("mapping")
                item.update(
                    source_table=table["source_table"],
                    operation=field["operation"],
                    inputs=inputs,
                    namespace=field.get("namespace"),
                    part=field.get("part"),
                    enum_entries=(
                        [
                            {"source_value": key, "target_value": value}
                            for key, value in entries.items()
                        ]
                        if entries is not None
                        else None
                    ),
                    needs_review=False,
                    explanation="Test fixture simulates a resolved review.",
                )
        self.packet["review"]["draft"]["questions"] = []
        self.packet["review"]["reviewer"] = "test_fixture"
        self.packet["review"]["confirmed"] = True

    def test_draft_deterministic_and_all_fields_unapproved(self):
        other = create_packet(
            self.source, self.target, scenario=SCENARIO, clarifications=self.rules
        )
        self.assertEqual(self.packet, other)
        context = self.packet["context"]
        self.assertEqual(len(context["draft"]["suggestions"]), 30)
        self.assertTrue(context["foreign_key_shape_matches"])
        self.assertEqual(
            context["table_assignment"],
            {
                table["target_table"]: table["source_table"]
                for table in self.reference["tables"]
            },
        )
        self.assertTrue(
            all(item["needs_review"] for item in context["draft"]["suggestions"])
        )
        self.assertFalse(self.packet["review"]["confirmed"])
        self.assertEqual(
            context["approved_business_requirements"]["approval_sha256"],
            self.rules["approval_sha256"],
        )

    def test_draft_metrics_are_recomputed_not_assumed(self):
        score = evaluate(self.packet["context"]["draft"], self.reference)
        self.assertEqual(score["covered_fields"], 30)
        self.assertEqual(score["operation_correct_fields"], 30)
        self.assertEqual(score["input_correct_fields"], 28)
        self.assertEqual(score["fully_correct_fields"], 18)
        self.assertEqual(score["fully_correct_without_review"], 0)

    def test_unconfirmed_or_unresolved_rejected(self):
        with self.assertRaises(ValueError):
            self.compile()
        self.packet["review"]["confirmed"] = True
        self.packet["review"]["reviewer"] = "test"
        self.packet["review"]["draft"]["questions"] = []
        with self.assertRaises(ValueError):
            self.compile()

    def test_strict_consent_and_execution_scope(self):
        self.resolve_with_reference_fixture()
        for invalid in (False, 1, "true"):
            self.packet["review"]["confirmed"] = invalid
            with self.assertRaises(ValueError):
                self.compile()
        self.packet["review"]["confirmed"] = True
        self.packet["review"]["migration_execution_authorized"] = True
        with self.assertRaises(ValueError):
            self.compile()

    def test_context_tampering_even_with_recomputed_digest(self):
        self.resolve_with_reference_fixture()
        self.packet["context"]["draft"]["suggestions"][0]["operation"] = "copy"
        self.packet["context_sha256"] = digest(self.packet["context"])
        with self.assertRaises(ValueError):
            self.compile()

    def test_changed_schema_rejects_review(self):
        self.resolve_with_reference_fixture()
        self.source["tables"][0]["columns"][0]["type"] = "INTEGER"
        with self.assertRaises(ValueError):
            self.compile()

    def test_modified_business_rule_requires_reapproval(self):
        self.resolve_with_reference_fixture()
        self.rules["rules"][0]["requirement"] = "Altered"
        with self.assertRaises(ValueError):
            self.compile()

    def test_full_fixture_review_shared_compiler(self):
        self.resolve_with_reference_fixture()
        result = self.compile()
        self.assertEqual(result["reviewed_fields"], 30)
        self.assertEqual(result["status"], "compiled_unapproved_candidate")
        self.assertFalse(result["approved"])
        self.assertFalse(result["migration_execution_authorized"])
        self.assertEqual(result["live_api_requests"], 0)
        self.assertEqual(result["destination_writes"], 0)
        self.assertIsNone(result["human_review_seconds"])
        plan = MigrationPlan.model_validate(result["plan"])
        self.assertEqual(plan.planner, "traditional")
        self.assertEqual(plan_digest(plan), result["plan_sha256"])
        self.assertEqual(validate_against_schemas(plan, self.source, self.target), [])
        self.assertEqual(
            evaluate(self.packet["review"]["draft"], self.reference)[
                "fully_correct_fields"
            ],
            30,
        )
        self.assertEqual(len(result["structurally_changed_fields"]), 12)

    def test_missing_and_duplicate_field_rejected(self):
        self.resolve_with_reference_fixture()
        suggestions = self.packet["review"]["draft"]["suggestions"]
        removed = suggestions.pop()
        with self.assertRaises(ValueError):
            self.compile()
        suggestions.append(removed)
        suggestions.append(copy.deepcopy(removed))
        with self.assertRaises(ValueError):
            self.compile()

    def test_wrong_relationship_and_unknown_input_rejected(self):
        self.resolve_with_reference_fixture()
        suggestions = self.packet["review"]["draft"]["suggestions"]
        fk = next(
            item
            for item in suggestions
            if item["target_table"] == "registered_vehicles"
            and item["target_column"] == "account_id"
        )
        fk["namespace"] = "incorrect"
        with self.assertRaises(ValueError):
            self.compile()
        fk["namespace"] = "legacy_parking.person"
        fk["inputs"][0]["column"] = "no_such_column"
        with self.assertRaises(ValueError):
            self.compile()

    def test_shared_in_memory_migration_and_independent_oracle(self):
        from backend.migrato.dry_run import transform_rows, validate_rows
        from examples.parking.fixtures.generate import generate
        from examples.parking.ground_truth.verify_records import verify_records

        self.resolve_with_reference_fixture()
        plan = MigrationPlan.model_validate(self.compile()["plan"])
        source = generate(seed=42)
        rows = transform_rows(plan, source)
        self.assertEqual(validate_rows(rows, self.target), [])
        verification = verify_records(source, rows)
        self.assertTrue(verification["passed"])
        self.assertEqual(verification["matched_records"], 10000)
        self.assertEqual(verification["matched_fields"], 63000)

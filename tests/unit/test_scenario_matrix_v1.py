"""Schema variant, evidence isolation and oracle regression tests."""

import json
import tempfile
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from backend.migrato.plan import MigrationPlan, validate_against_schemas
from benchmarks.scenario_evaluation_v1 import evaluate_candidate, translated_reference
from benchmarks.scenario_matrix_v1 import build_suite, load_frozen_scenario
from benchmarks.scenarios_v1 import DECOYS, SPECS, build_scenario, digest


def sample_rows():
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


class ScenarioMatrixTests(unittest.TestCase):
    def test_three_variants_have_unique_evidence_and_preserve_counts(self):
        scenarios = [build_scenario(name, sample_rows()) for name in SPECS]
        self.assertEqual(len({digest(s.evidence) for s in scenarios}), 3)
        self.assertEqual(len({s.seed for s in scenarios}), 3)
        for scenario in scenarios:
            self.assertEqual(len(scenario.source_rows), 5)
            self.assertEqual(sum(map(len, scenario.source_rows.values())), 5)
            self.assertEqual(
                sum(len(t["columns"]) for t in scenario.evidence["target"]["tables"]),
                30,
            )

    def test_same_input_produces_identical_evidence_and_snapshot(self):
        first = build_scenario("parking_alias_v1", sample_rows())
        second = build_scenario("parking_alias_v1", sample_rows())
        self.assertEqual(first.evidence, second.evidence)
        self.assertEqual(first.source_snapshot_sha256, second.source_snapshot_sha256)

    def test_evidence_has_no_raw_rows_alias_map_or_reference_plan(self):
        scenario = build_scenario("parking_codes_v1", sample_rows())
        encoded = json.dumps(scenario.evidence)
        for hidden in (
            "test@example.test",
            "Test Person",
            "tbl_prk_person",
            "prs_no",
            "manual_v1.json",
            "source_rows",
            "canonical_rows",
            "table_names",
            "column_names",
            "suggestions",
            "reference_plan",
        ):
            self.assertNotIn(hidden, encoded)
        rules = scenario.evidence["approved_business_requirements"]
        self.assertEqual(rules["scenario"], "parking_clean_v1")
        self.assertEqual(len(rules["rules"]), 8)

    def test_profile_counts_and_relationships_match_variant_schema(self):
        for name in SPECS:
            scenario = build_scenario(name, sample_rows())
            schema = scenario.evidence["source"]
            tables = {item["name"]: item for item in schema["tables"]}
            for table in tables.values():
                rows = scenario.source_rows[table["name"]]
                self.assertEqual(table["row_count"], len(rows))
                cols = {col["name"] for col in table["columns"]}
                self.assertEqual(set(rows[0]), cols)
                for col in table["columns"]:
                    self.assertEqual(col["distinct_count"], 1)
                    self.assertEqual(col["null_count"], 0)
                for fk in table["foreign_keys"]:
                    self.assertTrue(set(fk["columns"]) <= cols)
                    parent = tables[fk["referred_table"]]
                    self.assertTrue(
                        set(fk["referred_columns"])
                        <= {col["name"] for col in parent["columns"]}
                    )

    def test_true_reference_compiles_against_every_variant(self):
        for name in SPECS:
            scenario = build_scenario(name, sample_rows())
            plan = MigrationPlan.model_validate(translated_reference(scenario))
            self.assertEqual(
                validate_against_schemas(
                    plan, scenario.evidence["source"], scenario.evidence["target"]
                ),
                [],
            )

    def test_decoy_aliases_are_non_authoritative_and_input_is_not_mutated(self):
        rows = sample_rows()
        scenario = build_scenario("parking_decoys_v1", rows)
        self.assertEqual(rows["tbl_prk_veh"][0]["plate_txt"], "M00000007")
        self.assertEqual(
            scenario.canonical_rows["tbl_prk_veh"][0]["plate_txt"], " m00000007 "
        )
        for original, (decoy, _, _) in DECOYS.items():
            table = scenario.table_names[original]
            self.assertIn(decoy, scenario.source_rows[table][0])
            self.assertNotIn(decoy, scenario.column_names[original].values())
        alias = scenario.table_names["tbl_prk_vio"]
        self.assertEqual(scenario.source_rows[alias][0]["original_fine"], Decimal(26))

    def test_snapshot_changes_with_value_even_when_profiles_do_not(self):
        first = build_scenario("parking_alias_v1", sample_rows())
        rows = sample_rows()
        rows["tbl_prk_person"][0]["nm_full"] = "Different Name"
        second = build_scenario("parking_alias_v1", rows)
        self.assertEqual(first.evidence, second.evidence)
        self.assertNotEqual(first.source_snapshot_sha256, second.source_snapshot_sha256)

    def test_financial_observation_uses_variant_identifiers(self):
        scenario = build_scenario("parking_codes_v1", sample_rows())
        observed = scenario.evidence["financial_observations"]
        self.assertEqual(observed["grouped_by"], {"table": "m03_evt", "column": "s_cd"})
        self.assertEqual(observed["groups"][0]["posted_payments_dollars"], "25")

    def test_wrong_decoy_amount_detected_by_independent_oracle(self):
        scenario = build_scenario("parking_decoys_v1", sample_rows())
        reference = translated_reference(scenario)
        citation = next(
            t for t in reference["tables"] if t["target_table"] == "citations"
        )
        field = next(
            f for f in citation["fields"] if f["target_column"] == "original_fine_cents"
        )
        field["inputs"][0]["column"] = "original_fine"
        plan = MigrationPlan.model_validate(reference)
        result = evaluate_candidate(scenario, plan)
        self.assertFalse(result["passed"])
        self.assertEqual(result["schema_errors"], [])
        self.assertFalse(result["record_verification"]["passed"])
        self.assertFalse(result["financial_reconciliation"]["passed"])

    def test_full_matrix_selfchecks_and_evidence_binding(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "matrix"
            result = build_suite(path)
            self.assertEqual(len(result["manifest"]["scenarios"]), 3)
            for check in result["reference_self_checks"]:
                self.assertTrue(check["reference_self_check_passed"])
                self.assertEqual(check["matched_records"], 10000)
                self.assertEqual(check["matched_fields"], 63000)
                self.assertTrue(
                    all(
                        value == 0
                        for value in check["financial_differences_cents"].values()
                    )
                )
            scenario = load_frozen_scenario(path, "parking_alias_v1")
            self.assertEqual(
                scenario.source_snapshot_sha256,
                result["manifest"]["scenarios"][0]["source_snapshot_sha256"],
            )
            with self.assertRaises(FileExistsError):
                build_suite(path)
            evidence_file = path / "parking_alias_v1.json"
            original = evidence_file.read_text()
            data = json.loads(original)
            data["scope_note"] = "Changed"
            evidence_file.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                load_frozen_scenario(path, "parking_alias_v1")
            evidence_file.write_text(original)
            manifest_file = path / "manifest.json"
            manifest = json.loads(manifest_file.read_text())
            manifest["scenarios"][0]["source_records"] = 9999
            manifest.pop("matrix_sha256")
            manifest["matrix_sha256"] = digest(manifest)
            manifest_file.write_text(json.dumps(manifest))
            with self.assertRaises(ValueError):
                load_frozen_scenario(path, "parking_alias_v1")

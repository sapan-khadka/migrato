"""Recompute a descriptive, offline comparison using checked-in evidence."""

import hashlib
import json
from pathlib import Path

from backend.migrato.baseline import rank_mappings
from benchmarks.evaluate_structured import evaluate

ROOT = Path(__file__).resolve().parents[1]


def primary_source(item, source_table):
    inputs = item["inputs"]
    if not inputs or inputs[0]["kind"] != "column":
        return None
    first = inputs[0]
    if first.get("table") not in (None, source_table):
        return None
    return source_table, first["column"]


def reference_sources(reference):
    expected = {}
    for table in reference["tables"]:
        for field in table["fields"]:
            key = (table["target_table"], field["target_column"])
            source = primary_source(field, table["source_table"])
            if key in expected or source is None:
                raise ValueError(
                    "Reference must have unique fields with primary columns."
                )
            expected[key] = source
    if not expected:
        raise ValueError("Reference has no fields.")
    return expected


def score_ranker(ranking, expected):
    top1_tables = set()
    top3_tables = set()
    top1_fields = set()
    top3_fields = set()
    seen = set()
    reference_tables = {key[0]: value[0] for key, value in expected.items()}
    for mapping in ranking["mappings"]:
        target = mapping["target_table"]
        if target in seen:
            raise ValueError("Duplicate ranked target table.")
        seen.add(target)
        for rank, table in enumerate(mapping["candidates"][:3]):
            source = table["source_table"]
            if source == reference_tables.get(target):
                top3_tables.add(target)
                if rank == 0:
                    top1_tables.add(target)
            for column in table["columns"]:
                key = (target, column["target_column"])
                if key not in expected or source != expected[key][0]:
                    continue
                candidates = column["candidates"][:3]
                for index, candidate in enumerate(candidates):
                    if candidate["source_column"] == expected[key][1]:
                        top3_fields.add(key)
                        if rank == 0 and index == 0:
                            top1_fields.add(key)
    return {
        "kind": "ranked_schema_hints",
        "top1_correct_tables": len(top1_tables),
        "top3_correct_tables": len(top3_tables),
        "primary_source_top1_correct": len(top1_fields),
        "primary_source_in_top3_tables_and_columns": len(top3_fields),
        "fully_semantic_correct": None,
        "human_review_seconds": None,
        "end_to_end_planning_seconds": None,
        "fully_semantic_score_available": False,
        "missed_primary_source_at_top1": [
            ".".join(key) for key in sorted(set(expected) - top1_fields)
        ],
    }


def score_recorded(archive, reference, expected, stage):
    if (
        archive["scenario"] != "parking_clean_v1"
        or archive["stage"] != stage
        or archive["mode"] != "recorded_experiment"
        or archive["synthetic"] is not True
        or archive["approved"] is not False
        or archive["migration_execution_authorized"] is not False
    ):
        raise ValueError("Unexpected archived evidence scope.")
    proposal = archive["proposal"]
    semantic = evaluate(proposal, reference)
    actual = {
        (item["target_table"], item["target_column"]): primary_source(
            item, item["source_table"]
        )
        for item in proposal["suggestions"]
    }
    matched = {key for key, value in expected.items() if actual.get(key) == value}
    return {
        "kind": "recorded_structured_proposal",
        "model": archive["model"],
        "primary_source_correct": len(matched),
        "fully_semantic_correct": semantic["fully_correct_fields"],
        "fully_semantic_percent": semantic["fully_correct_percent"],
        "covered_fields": semantic["covered_fields"],
        "unexpected_fields": semantic["unexpected_fields"],
        "incorrect_semantic_fields": [
            f"{item['target_table']}.{item['target_column']}"
            for item in semantic["field_results"]
            if not item["fully_correct"]
        ],
        "recorded_usage": archive["recorded_usage"],
        "recorded_provider_elapsed_seconds": archive["recorded_elapsed_seconds"],
        "human_review_seconds": None,
        "end_to_end_planning_seconds": None,
    }


def build_report(root=ROOT):
    fingerprints = {}

    def read(path):
        data = (root / path).read_bytes()
        fingerprints[path] = hashlib.sha256(data).hexdigest()
        return json.loads(data)

    source = read("tests/fixtures/parking/legacypark.json")
    target = read("tests/fixtures/parking/parkflow.json")
    ranking = rank_mappings(source, target, top_k=3)
    reference = read("examples/parking/plans/manual_v1.json")
    expected = reference_sources(reference)
    initial = score_recorded(
        read("examples/parking/demo_evidence/initial.json"),
        reference,
        expected,
        "initial",
    )
    revised = score_recorded(
        read("examples/parking/demo_evidence/revised.json"),
        reference,
        expected,
        "revised",
    )
    return {
        "benchmark": "planning_replay_v1",
        "scenario": "parking_clean_v1",
        "synthetic": True,
        "mode": "offline_descriptive_replay",
        "expected_tables": len({key[0] for key in expected}),
        "expected_fields": len(expected),
        "traditional": score_ranker(ranking, expected),
        "recorded_ai_initial": initial,
        "recorded_ai_revised": revised,
        "historical_pair": {
            "reported_total_tokens": sum(
                stage["recorded_usage"]["total_tokens"] for stage in (initial, revised)
            ),
            "reported_provider_elapsed_seconds": round(
                sum(
                    stage["recorded_provider_elapsed_seconds"]
                    for stage in (initial, revised)
                ),
                4,
            ),
            "human_review_seconds": None,
            "end_to_end_planning_seconds": None,
            "total_cost": None,
        },
        "input_sha256": fingerprints,
        "live_api_requests": 0,
        "destination_writes": 0,
        "limitations": [
            "One known synthetic scenario; not a held-out trial.",
            "Primary source means reference source table plus first input column.",
            "Top-three scope is three tables and three columns within each table.",
            "Primary-source accuracy does not validate transformations.",
            "The traditional ranker supplies hints, not an executable plan.",
            "Archived AI used richer evidence and revision used human clarification.",
            "Revision is not a diagnostic-feedback experiment.",
            "Manual candidate is a reference, not a timed human baseline.",
            "Provider metrics are historical, not new calls or total workflow costs.",
        ],
    }


if __name__ == "__main__":
    print(json.dumps(build_report(), indent=2))

"""Evaluate AI mapping suggestions against a held-out reference."""

import json
from pathlib import Path


def evaluate(report, reference):
    expected = {
        (table["target_table"], field["target_column"]): {
            "source_table": table["source_table"],
            "source_column": field["inputs"][0]["column"],
            "operation": field["operation"],
        }
        for table in reference["tables"]
        for field in table["fields"]
    }

    suggestions = {}

    for item in report["suggestions"]:
        key = (item["target_table"], item["target_column"])

        if key in suggestions:
            raise ValueError(f"Duplicate suggestion: {key}")

        suggestions[key] = item

    results = []

    for key, truth in expected.items():
        actual = suggestions.get(key)

        if actual is None:
            status = "missing"
        elif (
            actual["source_table"] != truth["source_table"]
            or actual["source_column"] != truth["source_column"]
        ):
            status = "incorrect_source"
        elif actual["operation"] == "unknown":
            status = "unresolved"
        elif actual["operation"] != truth["operation"]:
            status = "incorrect_operation"
        else:
            status = "correct"

        results.append(
            {
                "target_table": key[0],
                "target_column": key[1],
                "status": status,
                "expected": truth,
                "actual": actual,
            }
        )

    counts = {
        status: sum(item["status"] == status for item in results)
        for status in (
            "correct",
            "missing",
            "unresolved",
            "incorrect_source",
            "incorrect_operation",
        )
    }

    total = len(expected)
    covered = total - counts["missing"]
    review_ready = sum(
        item["status"] == "correct"
        and item["actual"] is not None
        and item["actual"]["needs_review"] is False
        for item in results
    )

    return {
        "model": report["model"],
        "expected_fields": total,
        "covered_fields": covered,
        "unexpected_fields": [
            list(key) for key in sorted(set(suggestions) - set(expected))
        ],
        "counts": counts,
        "coverage_percent": round(covered / total * 100, 2),
        "mapping_accuracy_percent": round(counts["correct"] / total * 100, 2),
        "review_ready_count": review_ready,
        "review_ready_accuracy_percent": round(review_ready / total * 100, 2),
        "elapsed_seconds": report["elapsed_seconds"],
        "usage": report["usage"],
        "field_results": results,
    }


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]

    report = json.loads((root / "artifacts/planning/ai_first_draft.json").read_text())

    reference = json.loads((root / "examples/parking/plans/manual_v1.json").read_text())

    result = evaluate(report, reference)

    output = root / "artifacts/planning/ai_first_evaluation.json"
    output.write_text(json.dumps(result, indent=2) + "\n")

    print("=== AI MAPPING EVALUATION ===")

    for key, value in result.items():
        if key != "field_results":
            print(f"{key}: {value}")

    print("\n=== NON-CORRECT MAPPINGS ===")

    for item in result["field_results"]:
        if item["status"] != "correct":
            print(f"{item['target_table']}.{item['target_column']}: {item['status']}")

    print("\nSaved:", output)

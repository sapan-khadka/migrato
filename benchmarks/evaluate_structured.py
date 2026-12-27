"""Evaluate structured AI proposals against a held-out reference plan."""

import json
from pathlib import Path


def normalize_input(item, source_table):
    if item["kind"] == "column":
        if item.get("table") not in (None, source_table):
            raise ValueError("Conflicting column source table.")

        if any(
            item.get(key) is not None
            for key in ("value_column", "foreign_key", "local_key")
        ):
            raise ValueError("Unexpected aggregate parameters.")

        return {
            "kind": "column",
            "column": item["column"],
        }

    if item["kind"] == "sum":
        if item.get("column") is not None:
            raise ValueError("Unexpected aggregate column parameter.")

        return {
            "kind": "sum",
            "table": item["table"],
            "value_column": item["value_column"],
            "foreign_key": item["foreign_key"],
            "local_key": item["local_key"],
        }

    raise ValueError("Unsupported input kind.")


def normalize_parameters(operation, item, *, proposed):
    if operation == "stable_uuid":
        return {"namespace": item.get("namespace")}

    if operation == "split_name":
        return {"part": item.get("part")}

    if operation == "enum_map":
        if proposed:
            entries = item.get("enum_entries")
            if entries is None:
                return {"mapping": None}

            mapping = {}
            for entry in entries:
                key = entry["source_value"]
                if key in mapping:
                    raise ValueError("Duplicate enum source value.")
                mapping[key] = entry["target_value"]

            return {"mapping": mapping}

        return {"mapping": item.get("mapping")}

    return {}


def evaluate(report, reference):
    expected = {
        (table["target_table"], field["target_column"]): {
            "source_table": table["source_table"],
            "field": field,
        }
        for table in reference["tables"]
        for field in table["fields"]
    }

    proposed = {}

    for item in report["suggestions"]:
        key = (item["target_table"], item["target_column"])

        if key in proposed:
            raise ValueError(f"Duplicate target suggestion: {key}")

        proposed[key] = item

    results = []

    for key, truth in expected.items():
        actual = proposed.get(key)
        field = truth["field"]

        operation_correct = (
            actual is not None and actual["operation"] == field["operation"]
        )

        inputs_correct = (
            actual is not None
            and actual["source_table"] == truth["source_table"]
            and [
                normalize_input(item, actual["source_table"])
                for item in actual["inputs"]
            ]
            == [
                normalize_input(item, truth["source_table"]) for item in field["inputs"]
            ]
        )

        parameters_correct = (
            actual is not None
            and operation_correct
            and normalize_parameters(field["operation"], actual, proposed=True)
            == normalize_parameters(field["operation"], field, proposed=False)
        )

        fully_correct = operation_correct and inputs_correct and parameters_correct

        results.append(
            {
                "target_table": key[0],
                "target_column": key[1],
                "covered": actual is not None,
                "operation_correct": operation_correct,
                "inputs_correct": inputs_correct,
                "parameters_correct": parameters_correct,
                "fully_correct": fully_correct,
                "needs_review": (
                    actual["needs_review"] if actual is not None else None
                ),
            }
        )

    total = len(results)

    if total == 0:
        raise ValueError("Reference plan has no fields.")

    def count(key):
        return sum(item[key] is True for item in results)

    return {
        "expected_fields": total,
        "covered_fields": count("covered"),
        "operation_correct_fields": count("operation_correct"),
        "input_correct_fields": count("inputs_correct"),
        "parameter_correct_fields": count("parameters_correct"),
        "fully_correct_fields": count("fully_correct"),
        "fully_correct_percent": round(count("fully_correct") / total * 100, 2),
        "fully_correct_without_review": sum(
            item["fully_correct"] and item["needs_review"] is False for item in results
        ),
        "unexpected_fields": [
            list(key) for key in sorted(set(proposed) - set(expected))
        ],
        "field_results": results,
    }


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]

    report = json.loads(
        (root / "artifacts/planning/ai_structured_draft_v1.json").read_text()
    )

    reference = json.loads((root / "examples/parking/plans/manual_v1.json").read_text())

    result = evaluate(report, reference)

    output = root / "artifacts/planning/ai_structured_semantic_evaluation.json"
    output.write_text(json.dumps(result, indent=2) + "\n")

    for key, value in result.items():
        if key != "field_results":
            print(f"{key}: {value}")

    print("\n=== FIELDS NEEDING MORE WORK ===")

    for item in result["field_results"]:
        if not item["fully_correct"]:
            print(
                f"{item['target_table']}.{item['target_column']}: "
                f"operation={item['operation_correct']}, "
                f"inputs={item['inputs_correct']}, "
                f"parameters={item['parameters_correct']}"
            )

    print("\nSaved:", output)

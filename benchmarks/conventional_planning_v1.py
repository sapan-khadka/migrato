"""Create and compile a conventional review packet; no database or provider calls."""

import argparse
import json
from pathlib import Path

from backend.migrato.conventional import compile_review, create_packet

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = "parking_clean_v1"


def read(path):
    return json.loads(path.read_text())


def save(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, indent=2)
        file.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("draft", "compile"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--review", type=Path)
    args = parser.parse_args()
    if (args.action == "compile") != (args.review is not None):
        parser.error("--review is required only for compile.")
    source = read(ROOT / "tests/fixtures/parking/legacypark.json")
    target = read(ROOT / "tests/fixtures/parking/parkflow.json")
    rules = read(ROOT / "examples/parking/clarifications/business_rules_v1.json")
    if args.action == "draft":
        result = create_packet(source, target, scenario=SCENARIO, clarifications=rules)
        context = result["context"]
        summary = {
            "table_assignment": context["table_assignment"],
            "foreign_key_shape_matches": context["foreign_key_shape_matches"],
            "proposed_fields": len(context["draft"]["suggestions"]),
            "context_sha256": result["context_sha256"],
            "review_required": True,
        }
    else:
        result = compile_review(
            read(args.review), source, target, scenario=SCENARIO, clarifications=rules
        )
        summary = {key: value for key, value in result.items() if key != "plan"}
    save(args.output, result)
    print(json.dumps(summary, indent=2))
    print("Saved:", args.output)
    print("No AI calls or database writes.")


if __name__ == "__main__":
    main()

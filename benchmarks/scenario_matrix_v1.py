"""Freeze evidence for three synthetic schema variants without AI or database IO."""

import argparse
import json
from importlib.metadata import version
from pathlib import Path

from benchmarks.scenario_evaluation_v1 import self_check
from benchmarks.scenarios_v1 import SPECS, digest, generate_scenario


def save(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, indent=2)
        file.write("\n")


def scenario_entry(scenario):
    counts = {table: len(rows) for table, rows in scenario.source_rows.items()}
    fields = sum(
        len(table["columns"]) for table in scenario.evidence["target"]["tables"]
    )
    return {
        "scenario": scenario.name,
        "seed": scenario.seed,
        "scale": 1,
        "evidence_file": f"{scenario.name}.json",
        "evidence_sha256": digest(scenario.evidence),
        "source_snapshot_sha256": scenario.source_snapshot_sha256,
        "source_records": sum(counts.values()),
        "source_table_counts": counts,
        "target_fields": fields,
    }


def build_suite(output_dir):
    if output_dir.exists() or output_dir.is_symlink():
        raise FileExistsError("Output directory already exists; refuse overwrite.")
    entries = []
    evidence_files = {}
    checks = []
    for name in SPECS:
        scenario = generate_scenario(name)
        result = self_check(scenario)
        if not result["passed"]:
            raise ValueError(f"Reference self-check failed for {name}.")
        filename = f"{name}.json"
        entries.append(scenario_entry(scenario))
        evidence_files[filename] = scenario.evidence
        checks.append(
            {
                "scenario": name,
                "matched_records": result["record_verification"]["matched_records"],
                "matched_fields": result["record_verification"]["matched_fields"],
                "financial_differences_cents": result["financial_reconciliation"][
                    "differences_cents"
                ],
                "reference_self_check_passed": True,
            }
        )
    manifest = {
        "version": "scenario_matrix_v1",
        "synthetic": True,
        "fixture_generator_version": version("Faker"),
        "scenarios": entries,
        "live_api_requests": 0,
        "destination_writes": 0,
    }
    manifest["matrix_sha256"] = digest(manifest)
    output_dir.mkdir(parents=True, exist_ok=False)
    for filename, evidence in evidence_files.items():
        save(output_dir / filename, evidence)
    save(output_dir / "manifest.json", manifest)
    return {"manifest": manifest, "reference_self_checks": checks}


def load_frozen_scenario(output_dir, name):
    """Regenerate the evaluator data only if it matches the frozen evidence."""
    if name not in SPECS:
        raise ValueError("Unsupported scenario.")
    manifest = json.loads((output_dir / "manifest.json").read_text())
    unsigned = {key: value for key, value in manifest.items() if key != "matrix_sha256"}
    if (
        manifest.get("version") != "scenario_matrix_v1"
        or manifest.get("synthetic") is not True
        or manifest.get("matrix_sha256") != digest(unsigned)
        or manifest.get("fixture_generator_version") != version("Faker")
        or manifest.get("live_api_requests") != 0
        or manifest.get("destination_writes") != 0
    ):
        raise ValueError("Invalid or incompatible matrix manifest.")
    if [entry["scenario"] for entry in manifest["scenarios"]] != list(SPECS):
        raise ValueError("Unexpected scenario matrix membership.")
    entries = [entry for entry in manifest["scenarios"] if entry["scenario"] == name]
    if len(entries) != 1:
        raise ValueError("Missing or duplicate scenario entry.")
    entry = entries[0]
    filename = f"{name}.json"
    if (
        entry["evidence_file"] != filename
        or entry["seed"] != SPECS[name]["seed"]
        or entry["scale"] != 1
    ):
        raise ValueError("Unexpected scenario binding.")
    evidence = json.loads((output_dir / filename).read_text())
    scenario = generate_scenario(name)
    if (
        entry != scenario_entry(scenario)
        or digest(evidence) != entry["evidence_sha256"]
        or digest(scenario.evidence) != entry["evidence_sha256"]
        or scenario.source_snapshot_sha256 != entry["source_snapshot_sha256"]
        or scenario.evidence != evidence
    ):
        raise ValueError("Frozen evidence or source snapshot changed.")
    return scenario


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    result = build_suite(args.output_dir)
    print(json.dumps(result, indent=2))
    print("Saved planning evidence:", args.output_dir)
    print("Reference self-checks are not comparative planning trials.")
    print("No provider calls or database writes.")


if __name__ == "__main__":
    main()

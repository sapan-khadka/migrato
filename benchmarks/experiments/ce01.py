"""CE-01: controlled monetary transformation correction."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from backend.migrato.ai.correction import correct_proposal
from backend.migrato.ai.correction_provider import make_correction_callback
from backend.migrato.ai.structured import StructuredDraft
from examples.parking.fixtures.generate import generate
from examples.parking.ground_truth.verify_records import verify_records

ROOT = Path(__file__).resolve().parents[2]
MODEL = "gpt-5.4-mini-2026-03-17"
SCENARIO = "parking_clean_v1"
EXPERIMENT = "CE-01"


def load_experiment():
    fixtures = ROOT / "tests/fixtures/parking"

    source = json.loads((fixtures / "legacypark.json").read_text())
    target = json.loads((fixtures / "parkflow.json").read_text())

    source["dialect"] = "mysql"
    target["dialect"] = "postgresql"

    draft = StructuredDraft.model_validate_json(
        (fixtures / "known_correct_proposal.json").read_text()
    )

    clarifications = json.loads(
        (ROOT / "examples/parking/clarifications/business_rules_v1.json").read_text()
    )

    corrupted = draft.model_copy(deep=True)

    field = next(
        item
        for item in corrupted.suggestions
        if item.target_table == "transactions" and item.target_column == "amount_cents"
    )

    if field.operation != "dollars_to_cents":
        raise ValueError("Unexpected initial transformation.")

    field.operation = "copy"

    return (
        source,
        target,
        generate(seed=42, scale=1),
        corrupted,
        clarifications,
    )


def preview_experiment():
    source, target, rows, corrupted, clarifications = load_experiment()

    captured = []
    metrics = []

    def preview_parse(**kwargs):
        captured.append(
            {
                "model": kwargs["model"],
                "instructions": kwargs["instructions"],
                "input": json.loads(kwargs["input"]),
                "max_output_tokens": kwargs["max_output_tokens"],
                "store": kwargs["store"],
                "input_sha256": hashlib.sha256(kwargs["input"].encode()).hexdigest(),
                "input_bytes": len(kwargs["input"].encode()),
            }
        )

        # Return the unchanged corrupted proposal.
        # This is a local preview, not a successful AI repair.
        return SimpleNamespace(
            output_parsed=corrupted.model_copy(deep=True),
            model=kwargs["model"],
            usage=None,
        )

    client = SimpleNamespace(responses=SimpleNamespace(parse=preview_parse))

    callback = make_correction_callback(
        client,
        MODEL,
        source,
        target,
        clarifications=clarifications,
        scenario=SCENARIO,
        metrics=metrics,
    )

    result = correct_proposal(
        corrupted,
        source,
        target,
        rows,
        revise=callback,
        verifier=verify_records,
        max_attempts=2,
    )

    return {
        "experiment": EXPERIMENT,
        "scenario": SCENARIO,
        "mode": "offline_preview",
        "synthetic": True,
        "model": MODEL,
        "source_records": sum(len(items) for items in rows.values()),
        "injected_failure": "incorrect_monetary_transformation",
        "live_api_requests": 0,
        "destination_writes": result["destination_writes"],
        "migration_execution_authorized": False,
        "approved": False,
        "preview_requests": captured,
        "correction_result": result,
    }


def main():
    report = preview_experiment()

    output = ROOT / "artifacts/experiments/ce01_preview.json"
    output.parent.mkdir(parents=True, exist_ok=True)

    with output.open("x") as handle:
        json.dump(report, handle, indent=2)

    print(
        json.dumps(
            {
                "experiment": report["experiment"],
                "mode": report["mode"],
                "source_records": report["source_records"],
                "status": report["correction_result"]["status"],
                "preview_requests": len(report["preview_requests"]),
                "live_api_requests": report["live_api_requests"],
                "destination_writes": report["destination_writes"],
                "diagnostics": (report["preview_requests"][0]["input"]["diagnostics"]),
                "evidence_file": str(output),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

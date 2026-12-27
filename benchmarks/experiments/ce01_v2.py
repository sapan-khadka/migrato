"""CE-01 V2: offline preview of targeted AI correction."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from backend.migrato.ai.correction import correct_proposal
from backend.migrato.ai.patch import CorrectionPatch
from backend.migrato.ai.patch_provider import (
    make_patch_correction_callback,
)
from benchmarks.experiments.ce01 import (
    MODEL,
    SCENARIO,
    load_experiment,
)
from examples.parking.ground_truth.verify_records import verify_records

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "artifacts/experiments/ce01_v2_preview.json"


def preview_experiment():
    source, target, rows, corrupted, clarifications = load_experiment()

    requests = []
    metrics = []

    def preview_parse(**kwargs):
        raw_input = kwargs["input"].encode("utf-8")

        requests.append(
            {
                "model": kwargs["model"],
                "instructions": kwargs["instructions"],
                "input": json.loads(kwargs["input"]),
                "input_sha256": hashlib.sha256(raw_input).hexdigest(),
                "input_bytes": len(raw_input),
                "max_output_tokens": kwargs["max_output_tokens"],
                "store": kwargs["store"],
                "response_format": kwargs["text_format"].__name__,
            }
        )

        # A clarification is deliberately returned instead of a repair.
        # This checks the safety boundary without using a correct answer.
        payload = json.loads(kwargs["input"])

        patch = CorrectionPatch(
            base_digest=payload["base_digest"],
            replacements=[],
            questions=["Offline preview: no AI correction attempted."],
            assumptions=[],
        )

        return SimpleNamespace(
            output_parsed=patch,
            model=kwargs["model"],
            usage=None,
        )

    client = SimpleNamespace(responses=SimpleNamespace(parse=preview_parse))

    callback = make_patch_correction_callback(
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
        "experiment": "CE-01-V2",
        "mode": "offline_preview",
        "synthetic": True,
        "model": MODEL,
        "source_records": sum(len(table) for table in rows.values()),
        "live_api_requests": 0,
        "destination_writes": result["destination_writes"],
        "approved": result["approved"],
        "migration_execution_authorized": (result["migration_execution_authorized"]),
        "requests": requests,
        "correction_status": result["status"],
        "correction_attempts": result["correction_attempts"],
    }


def main():
    report = preview_experiment()

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    # Never overwrite the evidence from an earlier preview.
    with OUTPUT.open("x") as handle:
        json.dump(report, handle, indent=2)

    request = report["requests"][0]
    payload = request["input"]

    print(
        json.dumps(
            {
                "experiment": report["experiment"],
                "mode": report["mode"],
                "model": report["model"],
                "source_records": report["source_records"],
                "input_bytes": request["input_bytes"],
                "input_sha256": request["input_sha256"],
                "output_token_limit": request["max_output_tokens"],
                "response_format": request["response_format"],
                "authorized_target_fields": (payload["authorized_target_fields"]),
                "failing_mappings": len(payload["failing_mappings"]),
                "related_mappings": len(payload["related_mappings"]),
                "approved_business_requirements": len(
                    payload["approved_business_requirements"]
                ),
                "diagnostics": payload["diagnostics"],
                "correction_status": report["correction_status"],
                "live_api_requests": 0,
                "destination_writes": 0,
                "evidence_file": str(OUTPUT),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

"""Guarded live experiment for targeted AI correction."""

import hashlib
import json
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

from dotenv import dotenv_values
from openai import OpenAI

from backend.migrato.ai.compiler import compile_plan
from backend.migrato.ai.correction import correct_proposal
from backend.migrato.ai.patch import CorrectionPatch
from backend.migrato.ai.patch_provider import (
    make_patch_correction_callback,
)
from backend.migrato.ai.structured import StructuredDraft
from backend.migrato.dry_run import transform_rows, validate_rows
from benchmarks.experiments.ce01 import (
    MODEL,
    SCENARIO,
    load_experiment,
)
from benchmarks.experiments.ce01_v2 import preview_experiment
from examples.parking.ground_truth.verify_records import verify_records

ROOT = Path(__file__).resolve().parents[2]

EXPECTED_MODEL = "gpt-5.4-mini-2026-03-17"
EXPECTED_HASH = "1c2a13f33274a6100ee990b6e7187453dffdc9027b5f0fb45c6c22534ff4e99f"

MAX_REQUESTS = 1
MAX_OUTPUT_TOKENS = 4000

SCOPE = {("transactions", "amount_cents")}

PREVIEW = ROOT / "artifacts/experiments/ce01_v2_preview.json"
OUTPUT = ROOT / "artifacts/experiments/ce01_v2_live.json"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def new_report():
    return {
        "experiment": "CE-01-V2",
        "scenario": SCENARIO,
        "mode": "live",
        "synthetic": True,
        "model": EXPECTED_MODEL,
        "maximum_requests": MAX_REQUESTS,
        "automatic_retries": 0,
        "live_api_requests": 0,
        "destination_writes": 0,
        "approved": False,
        "migration_execution_authorized": False,
        "requests": [],
        "responses": [],
        "provider_usage": [],
        "provider_metrics": [],
        "status": "started",
        "success": False,
    }


def reviewed_request():
    preview = json.loads(PREVIEW.read_text())

    require(
        preview["synthetic"] is True,
        "Preview is not synthetic.",
    )
    require(
        preview["live_api_requests"] == 0,
        "Invalid preview request count.",
    )
    require(
        preview["destination_writes"] == 0,
        "Invalid preview write count.",
    )
    require(
        preview["approved"] is False
        and preview["migration_execution_authorized"] is False,
        "Invalid preview approval state.",
    )

    require(
        len(preview["requests"]) == 1,
        "Unexpected preview request count.",
    )

    request = preview["requests"][0]
    encoded = json.dumps(
        request["input"],
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    require(
        hashlib.sha256(encoded).hexdigest() == EXPECTED_HASH,
        "Reviewed payload hash mismatch.",
    )
    require(
        request["input_sha256"] == EXPECTED_HASH,
        "Recorded hash mismatch.",
    )
    require(
        len(encoded) == 9917,
        "Reviewed payload size mismatch.",
    )
    require(
        MODEL == EXPECTED_MODEL and request["model"] == EXPECTED_MODEL,
        "Unexpected model.",
    )
    require(
        request["max_output_tokens"] == MAX_OUTPUT_TOKENS
        and request["store"] is False
        and request["response_format"] == "CorrectionPatch",
        "Unexpected request configuration.",
    )
    require(
        preview_experiment()["requests"][0] == request,
        "Current preview differs from reviewed request.",
    )

    return request


def mapping_index(draft):
    return {
        (item.target_table, item.target_column): item.model_dump()
        for item in draft.suggestions
    }


def verify_final_result(result, original, source, target, rows):
    require(
        result["status"] == "review_required",
        "Correction is not ready for review.",
    )

    final = StructuredDraft.model_validate(result["final_proposal"])

    before = mapping_index(original)
    after = mapping_index(final)

    require(
        len(before) == len(after) == 30 and before.keys() == after.keys(),
        "Mapping coverage changed.",
    )

    changed = {key for key in before if before[key] != after[key]}

    require(
        changed == SCOPE,
        "Unexpected mapping changes.",
    )

    plan = compile_plan(final, source, target)

    transformed = transform_rows(plan, rows)

    require(
        not validate_rows(transformed, target),
        "Destination constraint validation failed.",
    )

    verification = verify_records(rows, transformed)

    require(
        verification["passed"] is True,
        "Independent reconciliation failed.",
    )
    require(
        verification["matched_records"] == 10000,
        "Record reconciliation incomplete.",
    )
    require(
        verification["matched_fields"] == 63000,
        "Field reconciliation incomplete.",
    )

    return {
        "changed_fields": [
            {"table": table, "column": column} for table, column in sorted(changed)
        ],
        "preserved_mappings": 29,
        "verification": verification,
    }


def run_experiment(report, client, checkpoint=lambda: None):
    reviewed = reviewed_request()

    source, target, rows, original, clarifications = load_experiment()

    require(
        sum(len(items) for items in rows.values()) == 10000,
        "Unexpected dataset size.",
    )

    def guarded_parse(**kwargs):
        require(
            report["live_api_requests"] < MAX_REQUESTS,
            "Live request budget exhausted.",
        )

        require(
            kwargs["model"] == EXPECTED_MODEL
            and kwargs["store"] is False
            and kwargs["max_output_tokens"] == MAX_OUTPUT_TOKENS
            and kwargs["text_format"] is CorrectionPatch
            and kwargs["instructions"] == reviewed["instructions"],
            "Unauthorized provider configuration.",
        )

        encoded = kwargs["input"].encode("utf-8")
        payload = json.loads(encoded)

        require(
            hashlib.sha256(encoded).hexdigest() == EXPECTED_HASH,
            "Outbound payload hash mismatch.",
        )
        require(
            payload == reviewed["input"],
            "Outbound payload differs from reviewed payload.",
        )
        require(
            payload["authorized_target_fields"]
            == [
                {
                    "table": "transactions",
                    "column": "amount_cents",
                }
            ],
            "Unauthorized correction scope.",
        )

        report["requests"].append(
            {
                "input_sha256": EXPECTED_HASH,
                "input_bytes": len(encoded),
                "payload": payload,
            }
        )

        report["live_api_requests"] += 1

        # Persist the attempted request before contacting the provider.
        checkpoint()

        started = perf_counter()
        response = client.responses.parse(**kwargs)

        usage = response.usage

        # Record usage before local patch validation.
        report["provider_usage"].append(
            {
                "model": response.model,
                "elapsed_seconds": round(perf_counter() - started, 4),
                "input_tokens": (usage.input_tokens if usage else None),
                "output_tokens": (usage.output_tokens if usage else None),
                "total_tokens": (usage.total_tokens if usage else None),
            }
        )

        report["responses"].append(
            {
                "model": response.model,
                "patch": (
                    response.output_parsed.model_dump(mode="json")
                    if response.output_parsed is not None
                    else None
                ),
            }
        )

        checkpoint()

        return response

    guarded_client = SimpleNamespace(responses=SimpleNamespace(parse=guarded_parse))

    callback = make_patch_correction_callback(
        guarded_client,
        MODEL,
        source,
        target,
        clarifications=clarifications,
        scenario=SCENARIO,
        metrics=report["provider_metrics"],
    )

    result = correct_proposal(
        original,
        source,
        target,
        rows,
        revise=callback,
        verifier=verify_records,
        max_attempts=MAX_REQUESTS,
    )

    report["correction_result"] = result
    report["status"] = result["status"]

    require(
        result["approved"] is False
        and result["migration_execution_authorized"] is False
        and result["destination_writes"] == 0,
        "Approval or execution boundary violated.",
    )

    if result["status"] == "review_required":
        report["final_verification"] = verify_final_result(
            result, original, source, target, rows
        )
        report["success"] = True

    checkpoint()


def main():
    reviewed_request()

    api_key = dotenv_values(ROOT / ".env").get("OPENAI_API_KEY")

    if not api_key:
        raise RuntimeError("OpenAI API key is not configured.")

    report = new_report()

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    # Prevent accidental repeated live experiments.
    with OUTPUT.open("x") as handle:
        json.dump(report, handle, indent=2)

    def checkpoint():
        temporary = OUTPUT.with_suffix(".tmp")
        temporary.write_text(json.dumps(report, indent=2))
        temporary.replace(OUTPUT)

    try:
        with OpenAI(
            api_key=api_key,
            max_retries=0,
            timeout=120.0,
        ) as client:
            run_experiment(report, client, checkpoint)

    except Exception as exc:
        report["status"] = "experiment_failed"
        report["success"] = False
        report["error_type"] = type(exc).__name__
        raise

    finally:
        checkpoint()

        print(
            json.dumps(
                {
                    "experiment": report["experiment"],
                    "status": report["status"],
                    "success": report["success"],
                    "live_api_requests": report["live_api_requests"],
                    "provider_usage": report["provider_usage"],
                    "final_verification": report.get("final_verification"),
                    "destination_writes": 0,
                    "migration_execution_authorized": False,
                    "evidence_file": str(OUTPUT),
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()

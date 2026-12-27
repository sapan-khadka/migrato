"""Authorized live CE-01 correction experiment."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from dotenv import dotenv_values
from openai import OpenAI

from backend.migrato.ai.correction import correct_proposal
from backend.migrato.ai.correction_provider import make_correction_callback
from backend.migrato.ai.structured import StructuredDraft
from benchmarks.experiments.ce01 import (
    MODEL,
    SCENARIO,
    load_experiment,
)
from examples.parking.ground_truth.verify_records import verify_records

ROOT = Path(__file__).resolve().parents[2]

EXPECTED_MODEL = "gpt-5.4-mini-2026-03-17"

EXPECTED_HASH = "91e8ea5b7faec3300792d3dd650be041682f419e1c2ef3ef0f4a63b62cfeb9fb"

MAX_REQUESTS = 2

OUTPUT = ROOT / "artifacts/experiments/ce01_live.json"
PREVIEW = ROOT / "artifacts/experiments/ce01_preview.json"


def collect_strings(value):
    if isinstance(value, str):
        return {value}

    if isinstance(value, dict):
        result = set()

        for key, item in value.items():
            result.add(key)
            result.update(collect_strings(item))

        return result

    if isinstance(value, list):
        result = set()

        for item in value:
            result.update(collect_strings(item))

        return result

    return set()


def run_experiment(report, client):
    source, target, rows, corrupted, clarifications = load_experiment()

    preview = json.loads(PREVIEW.read_text())
    reviewed = preview["preview_requests"][0]

    assert MODEL == EXPECTED_MODEL
    assert reviewed["model"] == EXPECTED_MODEL
    assert reviewed["input_sha256"] == EXPECTED_HASH
    assert preview["synthetic"] is True
    assert sum(len(items) for items in rows.values()) == 10000

    approved_strings = collect_strings(reviewed["input"])

    def guarded_parse(**kwargs):
        if report["live_api_requests"] >= MAX_REQUESTS:
            raise RuntimeError("Live request budget exhausted.")

        if (
            kwargs["model"] != EXPECTED_MODEL
            or kwargs["store"] is not False
            or kwargs["max_output_tokens"] != 16000
            or kwargs["text_format"] is not StructuredDraft
            or kwargs["instructions"] != reviewed["instructions"]
        ):
            raise ValueError("Unauthorized provider configuration.")

        encoded = kwargs["input"]
        payload = json.loads(encoded)

        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()

        if not report["live_api_requests"]:
            if digest != EXPECTED_HASH:
                raise ValueError("Reviewed payload hash mismatch.")

            if payload != reviewed["input"]:
                raise ValueError("Reviewed payload content mismatch.")
        else:
            if set(payload) != set(reviewed["input"]):
                raise ValueError("Unexpected correction payload.")

            for key in (
                "task",
                "source_schema",
                "target_schema",
                "approved_business_requirements",
            ):
                if payload[key] != reviewed["input"][key]:
                    raise ValueError("Approved evidence changed.")

            if collect_strings(payload) - approved_strings:
                raise ValueError("Second request contains unreviewed strings.")

        report["requests"].append(
            {
                "request_number": report["live_api_requests"] + 1,
                "input_sha256": digest,
                "input_bytes": len(encoded.encode("utf-8")),
                "payload": payload,
            }
        )

        report["live_api_requests"] += 1

        response = client.responses.parse(**kwargs)

        report["responses"].append(
            {
                "model": response.model,
                "proposal": (
                    response.output_parsed.model_dump(mode="json")
                    if response.output_parsed is not None
                    else None
                ),
            }
        )

        return response

    guarded_client = SimpleNamespace(responses=SimpleNamespace(parse=guarded_parse))

    callback = make_correction_callback(
        guarded_client,
        MODEL,
        source,
        target,
        clarifications=clarifications,
        scenario=SCENARIO,
        metrics=report["provider_metrics"],
    )

    result = correct_proposal(
        corrupted,
        source,
        target,
        rows,
        revise=callback,
        verifier=verify_records,
        max_attempts=MAX_REQUESTS,
    )

    report["correction_result"] = result

    assert result["approved"] is False
    assert result["migration_execution_authorized"] is False
    assert result["destination_writes"] == 0

    report["status"] = result["status"]


def main():
    config = dotenv_values(ROOT / ".env")
    api_key = config.get("OPENAI_API_KEY")

    if not api_key:
        raise RuntimeError("OpenAI API key is not configured.")

    report = {
        "experiment": "CE-01",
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
        "provider_metrics": [],
        "status": "started",
    }

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    # Reserve the evidence file before any paid request.
    with OUTPUT.open("x") as handle:
        json.dump(report, handle, indent=2)

    try:
        with OpenAI(
            api_key=api_key,
            max_retries=0,
            timeout=120.0,
        ) as client:
            run_experiment(report, client)

    except Exception as exc:
        report["status"] = "experiment_failed"
        report["error_type"] = type(exc).__name__
        raise

    finally:
        temporary = OUTPUT.with_suffix(".tmp")
        temporary.write_text(json.dumps(report, indent=2))
        temporary.replace(OUTPUT)

        print(
            json.dumps(
                {
                    "experiment": report["experiment"],
                    "status": report["status"],
                    "model": report["model"],
                    "live_api_requests": report["live_api_requests"],
                    "provider_metrics": report["provider_metrics"],
                    "destination_writes": report["destination_writes"],
                    "migration_execution_authorized": False,
                    "evidence_file": str(OUTPUT),
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()

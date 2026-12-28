"""Planning-only benchmark adapters. No evaluator or provider connection setup."""

import json
from time import perf_counter

from backend.migrato.ai.structured import StructuredDraft
from backend.migrato.ai.structured_planner import STRUCTURED_INSTRUCTIONS
from backend.migrato.conventional import create_packet

MAX_REQUEST_BYTES = 100_000
MAX_OUTPUT_TOKENS = 16_000

BENCHMARK_INSTRUCTIONS = """
Every condition receives the same synthetic schema, source descriptions, profiles,
observed aggregates and approved business requirements. Use those requirements;
do not invent entity meanings, units, namespaces or status values. Produce a
review-only StructuredDraft. The human must confirm the final candidate.
"""


def blank_draft(evidence):
    """A neutral form, not an automated proposal for the manual arm."""
    suggestions = []
    for table in evidence["target"]["tables"]:
        for column in table["columns"]:
            suggestions.append(
                {
                    "source_table": None,
                    "target_table": table["name"],
                    "target_column": column["name"],
                    "operation": "unknown",
                    "inputs": [],
                    "part": None,
                    "namespace": None,
                    "enum_entries": None,
                    "explanation": "",
                    "needs_review": True,
                    "confidence": 0.0,
                }
            )
    return StructuredDraft.model_validate(
        {"suggestions": suggestions, "questions": [], "assumptions": []}
    ).model_dump(mode="json")


def provider_proposal(evidence, *, client, model, previous=None, diagnostics=None):
    """Exactly one injected-client invocation; never instantiate or retry a provider."""
    if not isinstance(model, str) or not model.strip():
        raise ValueError("Explicit model required.")
    payload = {"evidence": evidence}
    instructions = STRUCTURED_INSTRUCTIONS + "\n" + BENCHMARK_INSTRUCTIONS
    if previous is not None:
        if not diagnostics:
            raise ValueError("Repair requires independent diagnostic categories.")
        prior = StructuredDraft.model_validate(previous).model_dump(mode="json")
        for item in prior["suggestions"]:
            item["explanation"] = ""
            item["confidence"] = 0.0
        prior["questions"] = []
        prior["assumptions"] = []
        payload["reviewed_proposal"] = prior
        payload["diagnostics"] = diagnostics
        instructions += (
            "\nPropose one diagnostic-assisted revision using the same evidence. "
            "The diagnostics contain no reference answers; retain review requirements."
        )
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    if len(encoded.encode()) > MAX_REQUEST_BYTES:
        raise ValueError("Benchmark request exceeds limit.")
    started = perf_counter()
    metrics = {
        "invocations_attempted": 1,
        "transport": "injected",
        "requested_model": model,
        "reported_model": None,
        "usage": None,
        "elapsed_seconds": None,
    }
    draft = None
    try:
        response = client.responses.parse(
            model=model,
            instructions=instructions,
            input=encoded,
            text_format=StructuredDraft,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            store=False,
        )
        metrics["reported_model"] = response.model
        usage = response.usage
        if usage is not None:
            items = {
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "total_tokens": usage.total_tokens,
            }
            if all(type(value) is int and value >= 0 for value in items.values()):
                metrics["usage"] = items
        if response.output_parsed is not None:
            draft = StructuredDraft.model_validate(
                response.output_parsed.model_dump()
            ).model_dump(mode="json")
    except Exception:  # noqa: BLE001
        # An injected-client failure is a recorded attempt, never a retry.
        # Do not disclose arbitrary provider error text.
        draft = None
    metrics["elapsed_seconds"] = round(perf_counter() - started, 6)
    return {
        "status": "draft_ready" if draft is not None else "provider_failed",
        "draft": draft,
        "provider": metrics,
    }


def prepare_proposal(
    evidence, arm, *, client=None, model=None, previous=None, diagnostics=None
):
    started = perf_counter()
    if arm in ("A", "B"):
        if (
            client is not None
            or model is not None
            or previous is not None
            or diagnostics is not None
        ):
            raise ValueError("Non-AI arms cannot invoke a provider.")
        if arm == "A":
            draft = blank_draft(evidence)
        else:
            # The human receives the full common evidence. The conventional
            # heuristic itself uses the schema/rankings; no extra answer data.
            draft = create_packet(
                evidence["source"],
                evidence["target"],
                scenario=evidence["scenario"],
                clarifications=None,
            )["context"]["draft"]
        result = {
            "status": "draft_ready",
            "draft": draft,
            "provider": {
                "invocations_attempted": 0,
                "transport": "none",
                "requested_model": None,
                "reported_model": None,
                "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
                "elapsed_seconds": 0.0,
            },
        }
    elif arm in ("C", "D"):
        if client is None:
            raise ValueError("AI arms require an explicitly injected client.")
        if arm == "C" and (previous is not None or diagnostics is not None):
            raise ValueError("Initial AI arm cannot receive diagnostic feedback.")
        if arm == "D" and (previous is None or not diagnostics):
            raise ValueError("Repair arm requires a reviewed parent and diagnostics.")
        result = provider_proposal(
            evidence,
            client=client,
            model=model,
            previous=previous,
            diagnostics=diagnostics,
        )
    else:
        raise ValueError("Unsupported benchmark arm.")
    result["planner_elapsed_seconds"] = round(perf_counter() - started, 6)
    return result

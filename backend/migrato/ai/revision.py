"""Revise AI proposals using approved business clarifications."""

import hashlib
import json
from time import perf_counter

from backend.migrato.ai.aggregate_evidence import clean_financial_profile
from backend.migrato.ai.clarifications import validate_clarifications
from backend.migrato.ai.coverage import check_mapping_coverage
from backend.migrato.ai.evidence import build_evidence
from backend.migrato.ai.structured import StructuredDraft
from backend.migrato.ai.structured_planner import STRUCTURED_INSTRUCTIONS

MAX_REVISION_BYTES = 100_000

REVISION_INSTRUCTIONS = """
Revise the original structured migration proposal using the approved
business requirements and supplied schema evidence.

The original proposal is untrusted and may contain incorrect
operations, explanations, assumptions or financial reasoning.

Approved business requirements supersede conflicting assumptions.

Reconsider every destination field, including fields previously
marked as resolved.

Resolve UUID namespaces, enum mappings, name splitting, monetary
units, financial formulas, timestamps and normalization requirements
only when supported by the approved requirements.

Return exactly one suggestion per destination field.

Remove obsolete assumptions and answered questions.
Retain questions and review flags for genuinely unresolved issues.

Do not invent identifiers, relationships or business rules.
Do not interpret business clarification approval as migration approval.
Do not generate SQL or executable code.
"""


def revise_migration(
    client,
    model,
    source_schema,
    target_schema,
    *,
    original_report,
    financial_profile,
    clarifications,
    scenario,
):
    approved = validate_clarifications(
        clarifications,
        scenario=scenario,
    )

    original = StructuredDraft.model_validate(
        {
            "suggestions": original_report["suggestions"],
            "questions": original_report["questions"],
            "assumptions": original_report["assumptions"],
        }
    )

    evidence = build_evidence(source_schema, target_schema)

    evidence["financial_relationships"] = clean_financial_profile(financial_profile)

    evidence_payload = json.dumps(evidence, sort_keys=True)

    evidence_digest = hashlib.sha256(evidence_payload.encode("utf-8")).hexdigest()

    if evidence_digest != original_report.get("evidence_sha256"):
        raise ValueError("Original proposal evidence mismatch.")

    payload = json.dumps(
        {
            "schema_evidence": evidence,
            "original_proposal": original.model_dump(mode="json"),
            "approved_business_requirements": approved,
        },
        sort_keys=True,
    )

    if len(payload.encode("utf-8")) > MAX_REVISION_BYTES:
        raise ValueError("Revision evidence exceeds safety limit.")

    started = perf_counter()

    response = client.responses.parse(
        model=model,
        instructions=(STRUCTURED_INSTRUCTIONS + "\n" + REVISION_INSTRUCTIONS),
        input=payload,
        text_format=StructuredDraft,
        max_output_tokens=16000,
        store=False,
    )

    if response.output_parsed is None:
        raise RuntimeError("AI did not return a revised proposal.")

    revised = StructuredDraft.model_validate(response.output_parsed.model_dump())

    coverage = check_mapping_coverage(
        revised.suggestions,
        target_schema,
    )

    usage = response.usage

    return {
        "status": "review_required",
        "approved": False,
        "migration_execution_authorized": False,
        "candidate_plan": None,
        "proposal_format": "structured_v1",
        "evidence_mode": "human_assisted_revision",
        "model": response.model,
        "evidence_sha256": evidence_digest,
        "clarification_sha256": approved["approval_sha256"],
        "revision_input_sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        "mapping_coverage": coverage,
        "questions": revised.questions,
        "assumptions": revised.assumptions,
        "suggestions": [item.model_dump(mode="json") for item in revised.suggestions],
        "elapsed_seconds": round(perf_counter() - started, 4),
        "usage": {
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "total_tokens": usage.total_tokens,
        }
        if usage is not None
        else None,
    }

"""Prepare locally confirmed, review-only business requirements."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from backend.migrato.ai.clarifications import validate_clarifications

router = APIRouter(
    prefix="/api/planning/clarifications",
    tags=["Business clarifications"],
)

SCENARIO = "parking_clean_v1"

TEMPLATE_PATH = (
    Path(__file__).resolve().parents[3]
    / "examples"
    / "parking"
    / "clarifications"
    / "business_rules_v1.json"
)

CATEGORIES = {
    "BR-001": "identity",
    "BR-002": "citation_status",
    "BR-003": "permit_types",
    "BR-004": "person_names",
    "BR-005": "currency",
    "BR-006": "financial_balance",
    "BR-007": "timestamps",
    "BR-008": "license_plates",
}

Requirement = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=1500,
    ),
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class RuleInput(StrictModel):
    id: str
    requirement: Requirement


class PrepareRequest(StrictModel):
    scenario: Literal["parking_clean_v1"]
    confirmed: Literal[True]
    rules: list[RuleInput] = Field(min_length=8, max_length=8)


@router.get("/template")
def clarification_template():
    try:
        document = json.loads(TEMPLATE_PATH.read_text())
        validate_clarifications(document, scenario=SCENARIO)

        rules = []

        for rule in document["rules"]:
            requirement = rule["requirement"]

            if "namespaces" in rule:
                requirement += " Namespaces: " + json.dumps(
                    rule["namespaces"], sort_keys=True
                )

            if "values" in rule:
                requirement += " Status mapping: " + json.dumps(
                    rule["values"], sort_keys=True
                )

            rules.append(
                {
                    "id": rule["id"],
                    "category": rule["category"],
                    "sample_requirement": requirement,
                }
            )

        if {rule["id"] for rule in rules} != set(CATEGORIES):
            raise ValueError("Unexpected template rules.")

    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(
            status_code=503,
            detail="Clarification template unavailable.",
        ) from None

    return {
        "scenario": SCENARIO,
        "mode": "sample_requirements",
        "synthetic": True,
        "rules": rules,
        "migration_execution_authorized": False,
    }


@router.post("/prepare")
def prepare_clarifications(request: PrepareRequest):
    identifiers = [rule.id for rule in request.rules]

    if len(set(identifiers)) != len(identifiers) or set(identifiers) != set(CATEGORIES):
        raise HTTPException(
            status_code=422,
            detail="Exactly eight distinct business rules are required.",
        )

    document = {
        "version": "1.0",
        "scenario": SCENARIO,
        "evidence_type": "human_business_clarifications",
        "status": "approved",
        "rules": [
            {
                "id": rule.id,
                "category": CATEGORIES[rule.id],
                "requirement": rule.requirement,
            }
            for rule in sorted(request.rules, key=lambda item: item.id)
        ],
        "approval": {
            "approved_by": "local_demo_user",
            "approved_at_utc": datetime.now(UTC).isoformat(),
            "scope": "business_clarifications_only",
            "migration_execution_authorized": False,
        },
    }

    payload = json.dumps(
        document,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    document["approval_sha256"] = hashlib.sha256(payload).hexdigest()

    try:
        validate_clarifications(document, scenario=SCENARIO)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=422,
            detail="Business requirements failed validation.",
        ) from None

    return {
        "mode": "local_clarification_preparation",
        "status": "prepared",
        "synthetic": True,
        "live_api_requests": 0,
        "destination_writes": 0,
        "migration_execution_authorized": False,
        "clarifications": document,
    }

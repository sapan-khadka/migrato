import hashlib
import json

import pytest

from backend.migrato.ai.clarifications import validate_clarifications


def approved_document():
    document = {
        "version": "1.0",
        "scenario": "test_scenario",
        "evidence_type": "human_business_clarifications",
        "status": "approved",
        "rules": [
            {
                "id": "BR-001",
                "requirement": "Preserve original identifiers.",
            }
        ],
        "approval": {
            "approved_by": "project_owner",
            "approved_at_utc": "2026-12-27T12:00:00+00:00",
            "scope": "business_clarifications_only",
            "migration_execution_authorized": False,
        },
    }

    payload = json.dumps(document, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )

    document["approval_sha256"] = hashlib.sha256(payload).hexdigest()

    return document


def test_approved_document_is_accepted():
    result = validate_clarifications(
        approved_document(),
        scenario="test_scenario",
    )

    assert len(result["rules"]) == 1


def test_pending_document_is_rejected():
    document = approved_document()
    document["status"] = "pending_review"

    with pytest.raises(ValueError, match="not approved"):
        validate_clarifications(document, scenario="test_scenario")


def test_modified_rule_is_rejected():
    document = approved_document()
    document["rules"][0]["requirement"] = "Changed requirement."

    with pytest.raises(ValueError, match="digest mismatch"):
        validate_clarifications(document, scenario="test_scenario")


def test_wrong_scenario_is_rejected():
    with pytest.raises(ValueError, match="scenario mismatch"):
        validate_clarifications(
            approved_document(),
            scenario="other_scenario",
        )


def test_execution_authorization_is_rejected():
    document = approved_document()
    document["approval"]["migration_execution_authorized"] = True

    with pytest.raises(ValueError, match="cannot authorize execution"):
        validate_clarifications(document, scenario="test_scenario")


def test_duplicate_rule_is_rejected():
    document = approved_document()
    document["rules"].append(document["rules"][0])

    with pytest.raises(ValueError, match="Duplicate"):
        validate_clarifications(document, scenario="test_scenario")


def test_invalid_approval_scope_is_rejected():
    document = approved_document()
    document["approval"]["scope"] = "migration_execution"

    with pytest.raises(ValueError, match="approval scope"):
        validate_clarifications(document, scenario="test_scenario")

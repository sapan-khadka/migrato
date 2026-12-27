"""Validate approved business clarification records."""

import hashlib
import hmac
import json

MAX_CLARIFICATION_BYTES = 20_000


def validate_clarifications(document, *, scenario):
    if document.get("version") != "1.0":
        raise ValueError("Unsupported clarification version.")

    if document.get("scenario") != scenario:
        raise ValueError("Clarification scenario mismatch.")

    if document.get("evidence_type") != "human_business_clarifications":
        raise ValueError("Invalid clarification evidence type.")

    if document.get("status") != "approved":
        raise ValueError("Business clarifications are not approved.")

    approval = document.get("approval", {})

    if approval.get("scope") != "business_clarifications_only":
        raise ValueError("Invalid approval scope.")

    if approval.get("migration_execution_authorized") is not False:
        raise ValueError("Clarification cannot authorize execution.")

    if not approval.get("approved_by"):
        raise ValueError("Missing approver.")

    if not approval.get("approved_at_utc"):
        raise ValueError("Missing approval timestamp.")

    rules = document.get("rules")

    if not isinstance(rules, list) or not 1 <= len(rules) <= 100:
        raise ValueError("Invalid clarification rules.")

    identifiers = set()

    for rule in rules:
        if not isinstance(rule, dict):
            raise TypeError("Invalid business rule.")

        identifier = rule.get("id")
        requirement = rule.get("requirement")

        if not isinstance(identifier, str) or not identifier.strip():
            raise ValueError("Missing rule identifier.")

        if identifier in identifiers:
            raise ValueError("Duplicate rule identifier.")

        if not isinstance(requirement, str) or not requirement.strip():
            raise ValueError("Missing rule requirement.")

        identifiers.add(identifier)

    unsigned = {
        key: value for key, value in document.items() if key != "approval_sha256"
    }

    payload = json.dumps(
        unsigned,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    if len(payload) > MAX_CLARIFICATION_BYTES:
        raise ValueError("Clarification document exceeds size limit.")

    digest = hashlib.sha256(payload).hexdigest()
    supplied = document.get("approval_sha256")

    if not isinstance(supplied, str) or not hmac.compare_digest(supplied, digest):
        raise ValueError("Clarification approval digest mismatch.")

    return {
        "scenario": scenario,
        "approval_sha256": digest,
        "rules": json.loads(json.dumps(rules)),
    }

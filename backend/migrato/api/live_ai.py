"""Bounded local AI planning for the synthetic parking scenario."""

import logging
import os
from threading import Lock
from typing import Literal

from dotenv import dotenv_values
from fastapi import APIRouter, HTTPException
from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field

from backend.migrato.ai.clarifications import validate_clarifications
from backend.migrato.ai.revision import revise_migration
from backend.migrato.ai.structured_planner import (
    propose_structured_migration,
)
from backend.migrato.api.clarifications import CATEGORIES
from backend.migrato.api.live_sessions import ProposalSessions
from backend.migrato.connections import create_migration_engines
from backend.migrato.discovery import discover_database
from examples.parking.profiling.financial import (
    profile_financial_relationships,
)

router = APIRouter(
    prefix="/api/planning/ai/live",
    tags=["Live AI planning"],
)

logger = logging.getLogger(__name__)

MODEL = "gpt-5.4-mini-2026-03-17"
SCENARIO = "parking_clean_v1"
MAX_REQUESTS = 2
MAX_OUTPUT_TOKENS = 16000

SOURCE_COLUMNS = {
    "tbl_prk_person": {
        "prs_no",
        "nm_full",
        "eml_addr",
        "created_on",
    },
    "tbl_prk_veh": {
        "veh_no",
        "prs_ref",
        "plate_txt",
        "plate_state",
    },
    "tbl_prk_vio": {
        "vio_no",
        "veh_ref",
        "issued_on",
        "ass_amt",
        "adj_amt",
        "stat_cd",
    },
    "tbl_prk_pmt": {
        "pmt_no",
        "vio_ref",
        "pmt_amt",
        "paid_on",
    },
    "tbl_prk_permit": {
        "permit_no",
        "veh_ref",
        "permit_kind",
        "starts_on",
        "exp_dt",
    },
}

TARGET_COLUMNS = {
    "account_holders": {
        "account_id",
        "legacy_person_id",
        "first_name",
        "last_name",
        "email",
        "created_at",
    },
    "registered_vehicles": {
        "vehicle_id",
        "legacy_vehicle_id",
        "account_id",
        "license_plate",
        "registration_state",
    },
    "citations": {
        "citation_id",
        "legacy_violation_id",
        "vehicle_id",
        "issued_at",
        "original_fine_cents",
        "adjustment_cents",
        "outstanding_balance_cents",
        "citation_status",
    },
    "transactions": {
        "transaction_id",
        "legacy_payment_id",
        "citation_id",
        "amount_cents",
        "paid_at",
    },
    "parking_passes": {
        "pass_id",
        "legacy_permit_id",
        "vehicle_id",
        "pass_type",
        "valid_from",
        "expires_at",
    },
}


def validate_demo_schema(schema, dialect, expected):
    tables = schema["tables"]

    if (
        schema["dialect"] != dialect
        or len(tables) != len(expected)
        or {table["name"] for table in tables} != set(expected)
    ):
        raise ValueError("Unsupported demonstration schema.")

    for table in tables:
        columns = table["columns"]
        allowed = expected[table["name"]]

        if (
            len(columns) != len(allowed)
            or {column["name"] for column in columns} != allowed
        ):
            raise ValueError("Unsupported demonstration columns.")


_budget_lock = Lock()
_requests_used = 0
_sessions = ProposalSessions()


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class GenerateRequest(StrictRequest):
    scenario: Literal["parking_clean_v1"]
    confirmed: Literal[True]


class RuleDocument(StrictRequest):
    id: str = Field(min_length=1, max_length=20)
    category: str = Field(min_length=1, max_length=40)
    requirement: str = Field(min_length=1, max_length=1500)


class ApprovalDocument(StrictRequest):
    approved_by: Literal["local_demo_user"]
    approved_at_utc: str = Field(min_length=1, max_length=80)
    scope: Literal["business_clarifications_only"]
    migration_execution_authorized: Literal[False]


class ClarificationDocument(StrictRequest):
    version: Literal["1.0"]
    scenario: Literal["parking_clean_v1"]
    evidence_type: Literal["human_business_clarifications"]
    status: Literal["approved"]
    rules: list[RuleDocument] = Field(min_length=8, max_length=8)
    approval: ApprovalDocument
    approval_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class RevisionRequest(StrictRequest):
    scenario: Literal["parking_clean_v1"]
    confirmed: Literal[True]
    proposal_id: str = Field(pattern=r"^[A-Za-z0-9_-]{32}$")
    clarifications: ClarificationDocument


def validate_revision_document(document: ClarificationDocument) -> dict:
    data = document.model_dump(mode="json")
    approved = validate_clarifications(data, scenario=SCENARIO)
    if {rule["id"]: rule["category"] for rule in approved["rules"]} != CATEGORIES:
        raise ValueError("Unexpected business clarification categories.")
    return data


def live_enabled():
    return os.environ.get("MIGRATO_LIVE_AI_ENABLED") == "1"


def provider_key():
    return os.environ.get("OPENAI_API_KEY") or dotenv_values(".env").get(
        "OPENAI_API_KEY"
    )


def reserve_request():
    global _requests_used

    with _budget_lock:
        if _requests_used >= MAX_REQUESTS:
            raise HTTPException(
                status_code=429,
                detail="Local AI request budget exhausted.",
            )

        _requests_used += 1


class BoundedResponses:
    """Reserve budget immediately before a provider request."""

    def __init__(self, responses):
        self.responses = responses
        self.called = False

    def parse(self, **kwargs):
        if self.called:
            raise RuntimeError("Multiple provider calls are prohibited.")

        if (
            kwargs.get("model") != MODEL
            or kwargs.get("store") is not False
            or kwargs.get("max_output_tokens") != MAX_OUTPUT_TOKENS
        ):
            raise RuntimeError("Provider request violates local policy.")

        reserve_request()
        self.called = True

        return self.responses.parse(**kwargs)


class BoundedClient:
    def __init__(self, client):
        self.responses = BoundedResponses(client.responses)


@router.get("/status")
def live_status():
    with _budget_lock:
        used = _requests_used

    return {
        "enabled": live_enabled(),
        "active_proposals": _sessions.available(),
        "proposal_storage": "server_process_memory",
        "provider_configured": bool(provider_key()),
        "scenario": SCENARIO,
        "model": MODEL,
        "synthetic_only": True,
        "request_limit": MAX_REQUESTS,
        "requests_used": used,
        "requests_remaining": MAX_REQUESTS - used,
        "max_output_tokens_per_request": MAX_OUTPUT_TOKENS,
        "budget_scope": "server_process",
        "migration_execution_authorized": False,
    }


@router.post("/generate")
def generate_proposal(request: GenerateRequest):
    if not live_enabled():
        raise HTTPException(
            status_code=403,
            detail="Live AI planning is disabled.",
        )

    key = provider_key()

    if not key:
        raise HTTPException(
            status_code=503,
            detail="AI provider is not configured.",
        )

    with _budget_lock:
        if _requests_used >= MAX_REQUESTS:
            raise HTTPException(
                status_code=429,
                detail="Local AI request budget exhausted.",
            )

    source = None
    target = None

    try:
        source, target = create_migration_engines()

        source_schema = discover_database(source, profile=True)
        target_schema = discover_database(target, profile=False)

        validate_demo_schema(source_schema, "mysql", SOURCE_COLUMNS)
        validate_demo_schema(target_schema, "postgresql", TARGET_COLUMNS)

        financial_profile = profile_financial_relationships(source)

        with OpenAI(
            api_key=key,
            max_retries=0,
            timeout=120.0,
        ) as client:
            bounded = BoundedClient(client)

            report = propose_structured_migration(
                bounded,
                MODEL,
                source_schema,
                target_schema,
                financial_profile=financial_profile,
            )

            if not bounded.responses.called:
                raise RuntimeError("Expected one provider request.")

        if (
            report["status"] != "review_required"
            or report["approved"] is not False
            or report["candidate_plan"] is not None
        ):
            raise RuntimeError("Unexpected proposal authorization.")

        proposal_id = _sessions.remember(report)

        return {
            **report,
            "proposal_id": proposal_id,
            "mode": "live_ai",
            "scenario": request.scenario,
            "live_api_requests": 1,
            "destination_writes": 0,
            "migration_execution_authorized": False,
        }

    except HTTPException:
        raise

    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Live AI planning failed: %s",
            type(exc).__name__,
        )

        raise HTTPException(
            status_code=503,
            detail=("Live AI planning failed. Check request budget before retrying."),
        ) from None

    finally:
        if source is not None:
            source.dispose()

        if target is not None:
            target.dispose()


@router.post("/revise")
def revise_proposal(request: RevisionRequest):
    """Revise one server-retained proposal with locally confirmed rules.

    No database writes, migration approval, executable SQL or arbitrary code.
    """
    if not live_enabled():
        raise HTTPException(status_code=403, detail="Live AI planning is disabled.")

    key = provider_key()
    if not key:
        raise HTTPException(status_code=503, detail="AI provider is not configured.")

    try:
        document = validate_revision_document(request.clarifications)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=422,
            detail="Business clarifications failed validation.",
        ) from None

    with _budget_lock:
        if _requests_used >= MAX_REQUESTS:
            raise HTTPException(
                status_code=429, detail="Local AI request budget exhausted."
            )

    try:
        original_report = _sessions.claim(request.proposal_id)
    except KeyError:
        raise HTTPException(
            status_code=404, detail="Original proposal is unavailable."
        ) from None
    except ValueError:
        raise HTTPException(
            status_code=409, detail="Original proposal already used for revision."
        ) from None

    source = None
    target = None
    bounded = None

    try:
        source, target = create_migration_engines()
        source_schema = discover_database(source, profile=True)
        target_schema = discover_database(target, profile=False)

        validate_demo_schema(source_schema, "mysql", SOURCE_COLUMNS)
        validate_demo_schema(target_schema, "postgresql", TARGET_COLUMNS)
        financial_profile = profile_financial_relationships(source)

        with OpenAI(api_key=key, max_retries=0, timeout=120.0) as client:
            bounded = BoundedClient(client)
            report = revise_migration(
                bounded,
                MODEL,
                source_schema,
                target_schema,
                original_report=original_report,
                financial_profile=financial_profile,
                clarifications=document,
                scenario=SCENARIO,
            )
            if not bounded.responses.called:
                raise RuntimeError("Expected one revision provider request.")

        if (
            report["status"] != "review_required"
            or report["approved"] is not False
            or report["candidate_plan"] is not None
            or report["migration_execution_authorized"] is not False
        ):
            raise RuntimeError("Unexpected revision authorization.")

        return {
            **report,
            "proposal_id": request.proposal_id,
            "mode": "live_ai_revision",
            "scenario": request.scenario,
            "live_api_requests": 1,
            "destination_writes": 0,
            "migration_execution_authorized": False,
        }

    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("Live AI revision failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail="Live AI revision failed. Check request budget before retrying.",
        ) from None
    finally:
        _sessions.finish(
            request.proposal_id,
            consumed=bounded is not None and bounded.responses.called,
        )
        if source is not None:
            source.dispose()
        if target is not None:
            target.dispose()

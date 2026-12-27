"""Bounded local AI planning for the synthetic parking scenario."""

import logging
import os
from threading import Lock
from typing import Literal

from dotenv import dotenv_values
from fastapi import APIRouter, HTTPException
from openai import OpenAI
from pydantic import BaseModel, ConfigDict

from backend.migrato.ai.structured_planner import (
    propose_structured_migration,
)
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


class GenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    scenario: Literal["parking_clean_v1"]
    confirmed: Literal[True]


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

        return {
            **report,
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

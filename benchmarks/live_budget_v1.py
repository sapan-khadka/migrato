"""Local immutable request slots for the single controlled synthetic cohort."""

import fcntl
import json
import os
import re
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from benchmarks.experiment_runner_v1 import read
from benchmarks.scenarios_v1 import SPECS, digest
from benchmarks.trial_planning_v1 import MAX_OUTPUT_TOKENS, MAX_REQUEST_BYTES

VERSION = "controlled_pilot_v1"
AUTHORIZATION_PHRASE = "AUTHORIZE UP TO 6 SYNTHETIC AI REQUESTS"
REQUEST_PHRASE = "MAKE ONE SYNTHETIC AI REQUEST"
SLOTS = tuple(f"{scenario}.{arm}" for scenario in SPECS for arm in ("C", "D"))
LIMIT = len(SLOTS)
# The provider receives a maximum output-token setting and a bounded input
# JSON document. Neither is an independently verified monetary spending cap.
TIMEOUT_SECONDS = 120
PROGRAM_FILES = (
    "live_budget_v1.py",
    "live_trials_v1.py",
    "experiment_runner_v1.py",
    "trial_planning_v1.py",
    "review_session_v1.py",
    "review_ui_v1.html",
    "review_ui_v1.js",
    "scenario_matrix_v1.py",
    "scenarios_v1.py",
    "scenario_evaluation_v1.py",
    "evaluate_structured.py",
    "../backend/migrato/baseline.py",
    "../backend/migrato/conventional.py",
    "../backend/migrato/plan.py",
    "../backend/migrato/relationships.py",
    "../backend/migrato/dry_run.py",
    "../backend/migrato/transformations.py",
    "../backend/migrato/preflight.py",
    "../backend/migrato/ai/clarifications.py",
    "../backend/migrato/ai/compiler.py",
    "../backend/migrato/ai/diagnostics.py",
    "../backend/migrato/ai/structured.py",
    "../backend/migrato/ai/structured_planner.py",
    "../examples/parking/fixtures/generate.py",
    "../examples/parking/ground_truth/verify_records.py",
    "../examples/parking/plans/manual_v1.json",
    "../examples/parking/clarifications/business_rules_v1.json",
    "../tests/fixtures/parking/legacypark.json",
    "../tests/fixtures/parking/parkflow.json",
)


def stamp():
    return datetime.now(UTC).isoformat()


def put(path, document):
    """Exclusive, durable local evidence. Partial/crashed claims fail closed."""
    with path.open("x", encoding="utf-8") as file:
        json.dump(document, file, indent=2, allow_nan=False)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())


def signed(document, key):
    return {**document, key: digest(document)}


def verify(document, key):
    if document.get(key) != digest({k: v for k, v in document.items() if k != key}):
        raise ValueError("Local evidence fingerprint differs.")


def program_sha():
    base = Path(__file__).resolve().parent
    return digest(
        {name: (base / name).read_text(encoding="utf-8") for name in PROGRAM_FILES}
    )


def build_manifest(matrix_manifest, model):
    if (
        not isinstance(model, str)
        or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", model) is None
    ):
        raise ValueError("Explicit provider model snapshot required.")
    verify(matrix_manifest, "matrix_sha256")
    if (
        matrix_manifest["version"] != "scenario_matrix_v1"
        or matrix_manifest["synthetic"] is not True
        or matrix_manifest["live_api_requests"] != 0
        or matrix_manifest["destination_writes"] != 0
        or [e["scenario"] for e in matrix_manifest["scenarios"]] != list(SPECS)
    ):
        raise ValueError("Unsupported frozen matrix.")
    return signed(
        {
            "version": VERSION,
            "synthetic": True,
            "matrix_sha256": matrix_manifest["matrix_sha256"],
            "scenario_bindings": [
                {
                    key: e[key]
                    for key in ("scenario", "evidence_sha256", "source_snapshot_sha256")
                }
                for e in matrix_manifest["scenarios"]
            ],
            "program_sha256": program_sha(),
            "model": model,
            "slots": list(SLOTS),
            "max_provider_invocations": LIMIT,
            "max_output_tokens_per_request": MAX_OUTPUT_TOKENS,
            "max_reserved_output_tokens": LIMIT * MAX_OUTPUT_TOKENS,
            "max_planning_payload_bytes_per_request": MAX_REQUEST_BYTES,
            "timeout_seconds": TIMEOUT_SECONDS,
            "sdk_retries": 0,
            "transport_retries": 0,
            "follow_redirects": False,
            "monetary_cap_enforced": False,
            "migration_execution_authorized": False,
            "created_at_utc": stamp(),
        },
        "cohort_sha256",
    )


def validate_manifest(manifest, matrix_manifest):
    verify(manifest, "cohort_sha256")
    expected = build_manifest(matrix_manifest, manifest["model"])
    expected["created_at_utc"] = manifest["created_at_utc"]
    expected = signed(
        {k: v for k, v in expected.items() if k != "cohort_sha256"}, "cohort_sha256"
    )
    if manifest != expected:
        raise ValueError("Cohort configuration, frozen matrix or program changed.")


def init_cohort(root, matrix_manifest, model):
    manifest = build_manifest(matrix_manifest, model)
    root.mkdir(parents=True, exist_ok=False)
    (root / "ledger").mkdir()
    (root / "attempts").mkdir()
    (root / "ledger.lock").touch(exist_ok=False)
    put(root / "cohort.json", manifest)
    return manifest


@contextmanager
def exclusive(root):
    """One local process at a time; OS releases lock if the process crashes."""
    path = root / "ledger.lock"
    if path.is_symlink() or not path.is_file():
        raise ValueError("Cohort lock missing or unsafe.")
    with path.open("r+b") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Another cohort operation is active.") from exc
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def authorize(root, manifest, *, confirmed_digest, phrase):
    if confirmed_digest != manifest["cohort_sha256"] or phrase != AUTHORIZATION_PHRASE:
        raise ValueError("Explicit authorization of the exact cohort is required.")
    if any((root / "ledger").iterdir()) or any((root / "attempts").iterdir()):
        raise ValueError("Cannot authorize a cohort with prior attempts.")
    authorization = signed(
        {
            "version": VERSION,
            "cohort_sha256": manifest["cohort_sha256"],
            "model": manifest["model"],
            "authorized_slots": manifest["slots"],
            "authorized_invocations": LIMIT,
            "authorized_at_utc": stamp(),
            "migration_execution_authorized": False,
        },
        "authorization_sha256",
    )
    put(root / "authorization.json", authorization)
    return authorization


def load_authorization(root, manifest, authorization_sha):
    path = root / "authorization.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("Cohort has no explicit authorization.")
    auth = read(path)
    verify(auth, "authorization_sha256")
    if (
        set(auth)
        != {
            "version",
            "cohort_sha256",
            "model",
            "authorized_slots",
            "authorized_invocations",
            "authorized_at_utc",
            "migration_execution_authorized",
            "authorization_sha256",
        }
        or auth["version"] != VERSION
        or auth["authorization_sha256"] != authorization_sha
        or auth["cohort_sha256"] != manifest["cohort_sha256"]
        or auth["model"] != manifest["model"]
        or auth["authorized_slots"] != manifest["slots"]
        or type(auth["authorized_invocations"]) is not int
        or auth["authorized_invocations"] != LIMIT
        or auth["migration_execution_authorized"] is not False
    ):
        raise ValueError("Authorization differs from frozen cohort.")
    return auth


def slot_name(scenario, arm):
    slot = f"{scenario}.{arm}"
    if slot not in SLOTS:
        raise ValueError("Unallocated request slot.")
    return slot


def ledger_paths(root, slot):
    if slot not in SLOTS:
        raise ValueError("Unallocated request slot.")
    return (
        root / "ledger" / f"{slot}.claim.json",
        root / "ledger" / f"{slot}.receipt.json",
    )


def valid_usage(usage):
    return (
        isinstance(usage, dict)
        and set(usage) == {"input_tokens", "output_tokens", "total_tokens"}
        and all(type(n) is int and n >= 0 for n in usage.values())
        and usage["input_tokens"] + usage["output_tokens"] == usage["total_tokens"]
    )


def ledger_status(root, manifest):
    ledger = root / "ledger"
    if ledger.is_symlink() or not ledger.is_dir():
        raise ValueError("Cohort ledger missing or unsafe.")
    allowed = {p.name for slot in SLOTS for p in ledger_paths(root, slot)}
    if any(
        p.name not in allowed or p.is_symlink() or not p.is_file()
        for p in ledger.iterdir()
    ):
        raise ValueError("Unexpected ledger evidence.")
    records = []
    for slot in SLOTS:
        claim_file, receipt_file = ledger_paths(root, slot)
        claim = read(claim_file) if claim_file.exists() else None
        receipt = read(receipt_file) if receipt_file.exists() else None
        if claim is None and receipt is not None:
            raise ValueError("Receipt without a request claim.")
        if claim is not None:
            verify(claim, "claim_sha256")
            if (
                claim["slot"] != slot
                or claim["cohort_sha256"] != manifest["cohort_sha256"]
                or claim["model"] != manifest["model"]
                or claim["max_output_tokens"] != MAX_OUTPUT_TOKENS
            ):
                raise ValueError("Request claim binding differs.")
        if receipt is not None:
            verify(receipt, "receipt_sha256")
            if (
                receipt["claim_sha256"] != claim["claim_sha256"]
                or receipt["slot"] != slot
                or receipt["status"]
                not in (
                    "draft_returned",
                    "no_draft",
                    "provider_failed",
                    "provider_contract_mismatch",
                )
                or (receipt["usage"] is not None and not valid_usage(receipt["usage"]))
            ):
                raise ValueError("Provider receipt binding differs.")
            for key, total in (
                ("cached_input_tokens", "input_tokens"),
                ("reasoning_output_tokens", "output_tokens"),
            ):
                count = receipt[key]
                if count is not None and (
                    receipt["usage"] is None
                    or type(count) is not int
                    or not 0 <= count <= receipt["usage"][total]
                ):
                    raise ValueError("Invalid provider usage detail.")
        records.append({"slot": slot, "claim": claim, "receipt": receipt})
    claimed = [r for r in records if r["claim"] is not None]
    unknown = [
        r["slot"]
        for r in claimed
        if r["receipt"] is None
        or r["receipt"]["usage"] is None
        or r["receipt"]["status"] in ("provider_failed", "provider_contract_mismatch")
        or r["receipt"]["reported_model"] != manifest["model"]
        or r["receipt"]["usage"]["output_tokens"] > MAX_OUTPUT_TOKENS
    ]
    known = [
        r["receipt"]["usage"]
        for r in claimed
        if r["receipt"] is not None and r["receipt"]["usage"] is not None
    ]
    return {
        "claimed_slots": len(claimed),
        "unused_slots": LIMIT - len(claimed),
        "reserved_output_tokens": len(claimed) * MAX_OUTPUT_TOKENS,
        "known_usage": {
            key: sum(u[key] for u in known)
            for key in ("input_tokens", "output_tokens", "total_tokens")
        },
        "blocked_by_unresolved_or_mismatched_attempts": unknown,
        "records": records,
        "destination_writes": 0,
        "monetary_cap_enforced": False,
    }


def claim_slot(root, manifest, auth, slot, request_sha):
    if load_authorization(root, manifest, auth["authorization_sha256"]) != auth:
        raise ValueError("Authorization does not match the persisted grant.")
    status = ledger_status(root, manifest)
    if any(
        r["claim"] is not None
        and r["claim"]["authorization_sha256"] != auth["authorization_sha256"]
        for r in status["records"]
    ):
        raise ValueError("Existing request claim belongs to a different grant.")
    if status["blocked_by_unresolved_or_mismatched_attempts"]:
        raise RuntimeError(
            "Unresolved provider outcome; stop the cohort without retrying."
        )
    if status["claimed_slots"] >= LIMIT or slot not in auth["authorized_slots"]:
        raise RuntimeError("Authorized request slots exhausted.")
    if slot.endswith(".D"):
        parent_slot = slot[:-1] + "C"
        parent = next(
            record for record in status["records"] if record["slot"] == parent_slot
        )
        if parent["receipt"] is None or parent["receipt"]["status"] != "draft_returned":
            raise ValueError("Repair requires the matching initial paid draft.")
    path, _ = ledger_paths(root, slot)
    claim = signed(
        {
            "slot": slot,
            "cohort_sha256": manifest["cohort_sha256"],
            "authorization_sha256": auth["authorization_sha256"],
            "model": manifest["model"],
            "request_sha256": request_sha,
            "max_output_tokens": MAX_OUTPUT_TOKENS,
            "claimed_at_utc": stamp(),
        },
        "claim_sha256",
    )
    put(path, claim)
    return claim

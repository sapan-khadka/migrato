"""Read-only, parking-specific candidate evaluation against independent rules."""

import hashlib
import json
from collections import Counter, defaultdict
from time import perf_counter

from sqlalchemy import MetaData, Table, func, select

from backend.migrato.dry_run import DryRunError, transform_rows, validate_rows
from examples.parking.ground_truth.verify_records import cents, verify_records


def source_snapshot_digest(rows):
    """Order-independent digest of the actual, bounded source snapshot."""
    canonical = {
        name: sorted(
            json.dumps(row, sort_keys=True, separators=(",", ":"), default=str)
            for row in records
        )
        for name, records in rows.items()
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def read_destination_counts(engine, target_schema):
    """Count existing rows; never inspect target row contents or begin a write."""
    if engine.dialect.name != "postgresql":
        raise ValueError("Unsupported destination dialect.")
    with engine.connect() as conn:
        conn.exec_driver_sql(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
        )
        try:
            metadata = MetaData()
            counts = {}
            for item in target_schema["tables"]:
                name = item["name"]
                table = Table(name, metadata, autoload_with=conn)
                count = conn.scalar(select(func.count()).select_from(table))
                if type(count) is not int or count < 0:
                    raise ValueError("Invalid destination count.")
                counts[name] = count
            return counts
        finally:
            conn.rollback()


def financial_checks(source, transformed):
    """Compare exact source and candidate totals independently of field mappings."""
    assessed = sum(cents(row["ass_amt"]) for row in source["tbl_prk_vio"])
    adjustments = sum(cents(row["adj_amt"]) for row in source["tbl_prk_vio"])
    payments = sum(cents(row["pmt_amt"]) for row in source["tbl_prk_pmt"])
    expected = {
        "assessed": assessed,
        "adjustments": adjustments,
        "payments": payments,
        "outstanding": assessed - adjustments - payments,
    }
    citations = transformed["citations"]
    transactions = transformed["transactions"]
    actual = {
        "assessed": sum(row["original_fine_cents"] for row in citations),
        "adjustments": sum(row["adjustment_cents"] for row in citations),
        "payments": sum(row["amount_cents"] for row in transactions),
        "outstanding": sum(row["outstanding_balance_cents"] for row in citations),
    }
    if not all(type(value) is int for value in actual.values()):
        raise ValueError("Non-integer candidate monetary totals.")
    differences = {key: actual[key] - value for key, value in expected.items()}

    payment_totals = defaultdict(int)
    invalid_payments = 0
    for row in transactions:
        amount = row["amount_cents"]
        if type(amount) is not int or amount < 0:
            invalid_payments += 1
        payment_totals[row["citation_id"]] += amount

    invalid_citations = 0
    for row in citations:
        original = row["original_fine_cents"]
        adjustment = row["adjustment_cents"]
        balance = row["outstanding_balance_cents"]
        paid = payment_totals[row["citation_id"]]
        status = row["citation_status"]
        if (
            any(type(value) is not int for value in (original, adjustment, balance))
            or min(original, adjustment, balance, paid) < 0
            or adjustment > original
            or balance != original - adjustment - paid
            or status not in {"open", "paid", "void"}
            or (status == "open" and balance <= 0)
            or (status == "paid" and (balance != 0 or paid <= 0))
            or (status == "void" and (adjustment != original or paid != 0))
        ):
            invalid_citations += 1

    # Derive status counts from the independent business contract.
    labels = {0: "open", 1: "paid", 2: "void"}
    expected_status = dict(
        Counter(labels[row["stat_cd"]] for row in source["tbl_prk_vio"])
    )
    actual_status = dict(Counter(row["citation_status"] for row in citations))
    return {
        "passed": not any(differences.values())
        and not invalid_citations
        and not invalid_payments
        and actual_status == expected_status,
        "expected_totals_cents": expected,
        "candidate_totals_cents": actual,
        "differences_cents": differences,
        "invalid_citations": invalid_citations,
        "invalid_payments": invalid_payments,
        "status_counts_match": actual_status == expected_status,
    }


def evaluate_rows(plan, source_rows, target_schema):
    """Transform in memory, validate constraints, and verify with an independent oracle."""
    started = perf_counter()
    counts = {
        mapping.target_table: len(source_rows[mapping.source_table])
        for mapping in plan.tables
    }
    result = {
        "source_records": sum(map(len, source_rows.values())),
        "expected_table_counts": counts,
        "transformed_records": None,
        "transformed_table_counts": None,
        "transformation_passed": False,
        "constraint_validation_passed": None,
        "constraint_errors": [],
        "license_plate_collision_count": None,
        "record_verification": None,
        "financial_reconciliation": None,
        "dry_run_passed": False,
        "failure": None,
    }
    transformed = None
    try:
        transformed = transform_rows(plan, source_rows)
    except DryRunError as exc:
        # The existing engine's diagnostic includes only target field, ordinal,
        # operation and exception type, never source values. Keep the safe form.
        result["failure"] = str(exc)
    except (ValueError, TypeError, KeyError, ArithmeticError):
        result["failure"] = "Transformation failed."
    if transformed is not None:
        result["transformation_passed"] = True
        actual_counts = {name: len(records) for name, records in transformed.items()}
        result["transformed_records"] = sum(actual_counts.values())
        result["transformed_table_counts"] = actual_counts
        try:
            errors = validate_rows(transformed, target_schema)
            # The destination uniqueness contract is (registration_state, plate).
            # Check this explicitly, even if a schema omitted the constraint.
            plates = Counter(
                (row["registration_state"], row["license_plate"])
                for row in transformed["registered_vehicles"]
            )
            collisions = sum(count - 1 for count in plates.values() if count > 1)
            result["license_plate_collision_count"] = collisions
            if collisions:
                errors.append("Normalized license-plate/state collisions.")
            if actual_counts != counts:
                errors.append("Transformed record counts differ from source counts.")
            result["constraint_errors"] = errors
            result["constraint_validation_passed"] = not errors
        except (ValueError, TypeError, KeyError, ArithmeticError):
            result["constraint_validation_passed"] = False
            result["constraint_errors"] = ["Candidate constraint validation failed."]
        # Keep checks independent; one failure must not suppress the other.
        try:
            result["record_verification"] = verify_records(source_rows, transformed)
        except (ValueError, TypeError, KeyError, ArithmeticError):
            result["failure"] = "Independent record verification could not complete."
        try:
            result["financial_reconciliation"] = financial_checks(
                source_rows, transformed
            )
        except (ValueError, TypeError, KeyError, ArithmeticError):
            result["failure"] = (
                "Independent financial reconciliation could not complete."
            )
        result["dry_run_passed"] = (
            result["constraint_validation_passed"] is True
            and result["record_verification"] is not None
            and result["record_verification"]["passed"] is True
            and result["financial_reconciliation"] is not None
            and result["financial_reconciliation"]["passed"] is True
        )
    result["elapsed_seconds"] = round(perf_counter() - started, 4)
    return result

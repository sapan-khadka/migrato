"""Independent record-level oracle for the clean parking scenario."""

from collections import Counter, defaultdict
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5


def expected_uuid(entity, legacy_id):
    namespace = uuid5(
        NAMESPACE_URL,
        f"legacy_parking.{entity}",
    )
    return uuid5(namespace, str(legacy_id))


def cents(value):
    amount = Decimal(value) * 100

    if not amount.is_finite():
        raise ValueError("Non-finite monetary value.")

    if amount != amount.to_integral_value():
        raise ValueError("Fractional cent encountered.")

    return int(amount)


def expected_records(source):
    expected = {
        "account_holders": [],
        "registered_vehicles": [],
        "citations": [],
        "transactions": [],
        "parking_passes": [],
    }

    payment_totals = defaultdict(int)

    for row in source["tbl_prk_pmt"]:
        payment_totals[row["vio_ref"]] += cents(row["pmt_amt"])

    for row in source["tbl_prk_person"]:
        first, last = row["nm_full"].split()

        expected["account_holders"].append(
            {
                "account_id": expected_uuid("person", row["prs_no"]),
                "legacy_person_id": row["prs_no"],
                "first_name": first,
                "last_name": last,
                "email": row["eml_addr"],
                "created_at": row["created_on"],
            }
        )

    for row in source["tbl_prk_veh"]:
        expected["registered_vehicles"].append(
            {
                "vehicle_id": expected_uuid("vehicle", row["veh_no"]),
                "legacy_vehicle_id": row["veh_no"],
                "account_id": expected_uuid("person", row["prs_ref"]),
                "license_plate": row["plate_txt"].strip().upper(),
                "registration_state": row["plate_state"],
            }
        )

    for row in source["tbl_prk_vio"]:
        assessed = cents(row["ass_amt"])
        adjustment = cents(row["adj_amt"])
        paid = payment_totals[row["vio_no"]]
        balance = assessed - adjustment - paid

        status = {
            0: "open",
            1: "paid",
            2: "void",
        }[row["stat_cd"]]

        if min(assessed, adjustment, paid, balance) < 0:
            raise ValueError("Invalid source financial values.")

        expected["citations"].append(
            {
                "citation_id": expected_uuid("citation", row["vio_no"]),
                "legacy_violation_id": row["vio_no"],
                "vehicle_id": expected_uuid("vehicle", row["veh_ref"]),
                "issued_at": row["issued_on"],
                "original_fine_cents": assessed,
                "adjustment_cents": adjustment,
                "outstanding_balance_cents": balance,
                "citation_status": status,
            }
        )

    for row in source["tbl_prk_pmt"]:
        expected["transactions"].append(
            {
                "transaction_id": expected_uuid("payment", row["pmt_no"]),
                "legacy_payment_id": row["pmt_no"],
                "citation_id": expected_uuid("citation", row["vio_ref"]),
                "amount_cents": cents(row["pmt_amt"]),
                "paid_at": row["paid_on"],
            }
        )

    for row in source["tbl_prk_permit"]:
        expected["parking_passes"].append(
            {
                "pass_id": expected_uuid("permit", row["permit_no"]),
                "legacy_permit_id": row["permit_no"],
                "vehicle_id": expected_uuid("vehicle", row["veh_ref"]),
                "pass_type": row["permit_kind"],
                "valid_from": row["starts_on"],
                "expires_at": row["exp_dt"],
            }
        )

    return expected


LEGACY_KEYS = {
    "account_holders": "legacy_person_id",
    "registered_vehicles": "legacy_vehicle_id",
    "citations": "legacy_violation_id",
    "transactions": "legacy_payment_id",
    "parking_passes": "legacy_permit_id",
}


def verify_records(source, actual):
    expected = expected_records(source)

    errors = Counter()
    table_results = {}
    checked_fields = 0
    matched_fields = 0
    matched_records = 0

    for name in sorted(set(actual) - set(expected)):
        errors[f"{name}: unexpected table"] += 1

    for name, expected_rows in expected.items():
        key = LEGACY_KEYS[name]
        actual_rows = actual.get(name, [])

        expected_index = {row[key]: row for row in expected_rows}

        actual_index = {}

        for row in actual_rows:
            if key not in row:
                errors[f"{name}: missing legacy identifier"] += 1
                continue

            legacy_id = row[key]

            if legacy_id in actual_index:
                errors[f"{name}: duplicate legacy identifier"] += 1

            actual_index[legacy_id] = row

        missing = set(expected_index) - set(actual_index)
        unexpected = set(actual_index) - set(expected_index)

        if missing:
            errors[f"{name}: missing records"] += len(missing)

        if unexpected:
            errors[f"{name}: unexpected records"] += len(unexpected)

        table_matched = 0

        for legacy_id, expected_row in expected_index.items():
            actual_row = actual_index.get(legacy_id)

            checked_fields += len(expected_row)

            if actual_row is None:
                continue

            correct = True

            extra_fields = set(actual_row) - set(expected_row)

            if extra_fields:
                errors[f"{name}: unexpected fields"] += len(extra_fields)
                correct = False

            for field, value in expected_row.items():
                if field not in actual_row or actual_row[field] != value:
                    errors[f"{name}.{field}: mismatch"] += 1
                    correct = False
                else:
                    matched_fields += 1

            if correct:
                table_matched += 1

        matched_records += table_matched

        table_results[name] = {
            "expected_records": len(expected_rows),
            "actual_records": len(actual_rows),
            "matched_records": table_matched,
            "missing_records": len(missing),
            "unexpected_records": len(unexpected),
        }

    return {
        "passed": not errors,
        "expected_records": sum(map(len, expected.values())),
        "actual_records": sum(map(len, actual.values())),
        "matched_records": matched_records,
        "expected_fields": checked_fields,
        "matched_fields": matched_fields,
        "table_results": table_results,
        "error_count": sum(errors.values()),
        "errors": dict(sorted(errors.items())),
    }

"""Build the reference plan for the fictional parking migration."""

import json
from pathlib import Path


def field(target, source, operation="copy", **options):
    return {
        "target_column": target,
        "operation": operation,
        "inputs": [{"kind": "column", "column": source}],
        **options,
    }


def identifier(target, source, entity):
    return field(
        target,
        source,
        "stable_uuid",
        namespace=f"legacy_parking.{entity}",
    )


def table(source, target, fields):
    return {
        "source_table": source,
        "target_table": target,
        "fields": fields,
    }


def build_plan():
    return {
        "version": "1.0",
        "planner": "manual",
        "tables": [
            table(
                "tbl_prk_person",
                "account_holders",
                [
                    identifier("account_id", "prs_no", "person"),
                    field("legacy_person_id", "prs_no"),
                    field("first_name", "nm_full", "split_name", part="first"),
                    field("last_name", "nm_full", "split_name", part="last"),
                    field("email", "eml_addr"),
                    field("created_at", "created_on"),
                ],
            ),
            table(
                "tbl_prk_veh",
                "registered_vehicles",
                [
                    identifier("vehicle_id", "veh_no", "vehicle"),
                    field("legacy_vehicle_id", "veh_no"),
                    identifier("account_id", "prs_ref", "person"),
                    field("license_plate", "plate_txt", "normalize_plate"),
                    field("registration_state", "plate_state"),
                ],
            ),
            table(
                "tbl_prk_vio",
                "citations",
                [
                    identifier("citation_id", "vio_no", "citation"),
                    field("legacy_violation_id", "vio_no"),
                    identifier("vehicle_id", "veh_ref", "vehicle"),
                    field("issued_at", "issued_on"),
                    field("original_fine_cents", "ass_amt", "dollars_to_cents"),
                    field("adjustment_cents", "adj_amt", "dollars_to_cents"),
                    {
                        "target_column": "outstanding_balance_cents",
                        "operation": "outstanding_cents",
                        "inputs": [
                            {
                                "kind": "column",
                                "column": "ass_amt",
                            },
                            {
                                "kind": "column",
                                "column": "adj_amt",
                            },
                            {
                                "kind": "sum",
                                "table": "tbl_prk_pmt",
                                "value_column": "pmt_amt",
                                "foreign_key": "vio_ref",
                                "local_key": "vio_no",
                            },
                        ],
                    },
                    field(
                        "citation_status",
                        "stat_cd",
                        "enum_map",
                        mapping={
                            "0": "open",
                            "1": "paid",
                            "2": "void",
                        },
                    ),
                ],
            ),
            table(
                "tbl_prk_pmt",
                "transactions",
                [
                    identifier("transaction_id", "pmt_no", "payment"),
                    field("legacy_payment_id", "pmt_no"),
                    identifier("citation_id", "vio_ref", "citation"),
                    field("amount_cents", "pmt_amt", "dollars_to_cents"),
                    field("paid_at", "paid_on"),
                ],
            ),
            table(
                "tbl_prk_permit",
                "parking_passes",
                [
                    identifier("pass_id", "permit_no", "permit"),
                    field("legacy_permit_id", "permit_no"),
                    identifier("vehicle_id", "veh_ref", "vehicle"),
                    field("pass_type", "permit_kind"),
                    field("valid_from", "starts_on"),
                    field("expires_at", "exp_dt"),
                ],
            ),
        ],
    }


if __name__ == "__main__":
    path = Path(__file__).with_name("manual_v1.json")

    path.write_text(json.dumps(build_plan(), indent=2) + "\n")

    print("Created:", path)

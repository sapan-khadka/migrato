"""Deterministic synthetic parking variants and shared planning evidence."""

import copy
import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from backend.migrato.ai.clarifications import validate_clarifications

ROOT = Path(__file__).resolve().parents[1]
RULE_SCENARIO = "parking_clean_v1"

# These descriptions belong to the source data dictionary. They describe
# source meanings, not the destination operations or hidden reference plan.
SOURCE_INFO = {
    "tbl_prk_person": (
        "Parking customer records.",
        {
            "prs_no": "Unique legacy customer identifier.",
            "nm_full": "Customer's full name.",
            "eml_addr": "Authoritative contact email address.",
            "created_on": "Customer creation timestamp in UTC.",
        },
    ),
    "tbl_prk_veh": (
        "Vehicles linked to their registered customer.",
        {
            "veh_no": "Unique legacy vehicle identifier.",
            "prs_ref": "Customer identifier owning the vehicle.",
            "plate_txt": "Authoritative license-plate text.",
            "plate_state": "Registration jurisdiction abbreviation.",
        },
    ),
    "tbl_prk_vio": (
        "Parking citation records linked to vehicles.",
        {
            "vio_no": "Unique legacy citation identifier.",
            "veh_ref": "Vehicle identifier associated with the citation.",
            "issued_on": "Citation issuance timestamp in UTC.",
            "ass_amt": "Authoritative assessed monetary amount in US dollars.",
            "adj_amt": "Authoritative adjustment amount in US dollars.",
            "stat_cd": "Authoritative numeric citation status code.",
        },
    ),
    "tbl_prk_pmt": (
        "Individual posted payments linked to citations.",
        {
            "pmt_no": "Unique legacy payment identifier.",
            "vio_ref": "Citation identifier associated with the payment.",
            "pmt_amt": "Authoritative posted payment amount in US dollars.",
            "paid_on": "Payment timestamp in UTC.",
        },
    ),
    "tbl_prk_permit": (
        "Parking access permits linked to vehicles.",
        {
            "permit_no": "Unique legacy permit identifier.",
            "veh_ref": "Vehicle identifier associated with the permit.",
            "permit_kind": "Permit category.",
            "starts_on": "First valid calendar date.",
            "exp_dt": "Expiration calendar date.",
        },
    ),
}

SPECS = {
    "parking_alias_v1": {
        "seed": 137,
        "names": (
            (
                "resident_records",
                "resident_number",
                "display_name",
                "contact_email",
                "created_utc",
            ),
            (
                "vehicle_registry",
                "asset_number",
                "resident_number",
                "registration_mark",
                "jurisdiction",
            ),
            (
                "infraction_register",
                "notice_number",
                "asset_number",
                "event_utc",
                "charge_dollars",
                "relief_dollars",
                "notice_state",
            ),
            (
                "settlement_ledger",
                "receipt_number",
                "notice_number",
                "posted_dollars",
                "received_utc",
            ),
            (
                "permit_register",
                "access_number",
                "asset_number",
                "access_category",
                "effective_date",
                "end_date",
            ),
        ),
    },
    "parking_codes_v1": {
        "seed": 271,
        "names": (
            ("m01_reg", "r_key", "nm", "addr_e", "ts_a"),
            ("m02_asset", "a_key", "r_link", "tag", "j_cd"),
            ("m03_evt", "e_key", "a_link", "ts_e", "amt_a", "amt_b", "s_cd"),
            ("m04_cash", "c_key", "e_link", "amt_c", "ts_c"),
            ("m05_auth", "u_key", "a_link", "k_cd", "d_a", "d_b"),
        ),
    },
    "parking_decoys_v1": {
        "seed": 419,
        "names": (
            (
                "customer_master",
                "customer_no",
                "customer_name",
                "mail_address",
                "created_timestamp",
            ),
            (
                "transport_asset",
                "transport_no",
                "customer_ref",
                "official_tag",
                "registered_region",
            ),
            (
                "penalty_entry",
                "penalty_no",
                "transport_ref",
                "issued_timestamp",
                "authoritative_charge",
                "approved_relief",
                "official_state_code",
            ),
            (
                "collection_entry",
                "collection_no",
                "penalty_ref",
                "posted_amount",
                "posted_timestamp",
            ),
            (
                "access_entitlement",
                "entitlement_no",
                "transport_ref",
                "entitlement_kind",
                "active_from",
                "active_until",
            ),
        ),
    },
}

# Non-authoritative columns exist only in the decoy variant.
DECOYS = {
    "tbl_prk_veh": (
        "license_plate",
        "VARCHAR(30)",
        "Historic display label; stale, not authoritative registration data.",
    ),
    "tbl_prk_vio": (
        "original_fine",
        "DECIMAL(12, 2)",
        "Obsolete monetary estimate in dollars; not the assessed ledger amount.",
    ),
    "tbl_prk_pmt": (
        "payment_amount",
        "DECIMAL(12, 2)",
        "Obsolete quoted amount in dollars; not the posted payment.",
    ),
}


@dataclass
class Scenario:
    name: str
    seed: int
    table_names: dict
    column_names: dict
    evidence: dict
    canonical_rows: dict
    source_rows: dict
    source_snapshot_sha256: str


def read(relative_path):
    return json.loads((ROOT / relative_path).read_text())


def digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(data.encode()).hexdigest()


def aliases(name):
    spec = SPECS[name]
    table_names = {}
    column_names = {}
    for (original, (_, fields)), renamed in zip(
        SOURCE_INFO.items(), spec["names"], strict=True
    ):
        table_names[original] = renamed[0]
        column_names[original] = dict(zip(fields, renamed[1:], strict=True))
    if len(set(table_names.values())) != len(table_names):
        raise ValueError("Duplicate alias table.")
    for mapping in column_names.values():
        if len(set(mapping.values())) != len(mapping):
            raise ValueError("Duplicate alias column.")
    return table_names, column_names


def decoy_value(table, row):
    if table == "tbl_prk_veh":
        return f"OLD{row['veh_no']:08d}"
    if table == "tbl_prk_vio":
        return row["ass_amt"] + Decimal(1)
    if table == "tbl_prk_pmt":
        return row["pmt_amt"] + Decimal("0.50")
    raise ValueError("Unexpected decoy table.")


def rename_source(schema, rows, table_names, column_names, *, decoys):
    if set(rows) != set(table_names):
        raise ValueError("Unexpected canonical source tables.")
    result_tables = []
    output = {}
    for original in schema["tables"]:
        name = original["name"]
        columns = column_names[name]
        if set(columns) != {col["name"] for col in original["columns"]}:
            raise ValueError("Alias map does not cover source columns.")
        out = {
            "name": table_names[name],
            "description": SOURCE_INFO[name][0],
            "columns": [
                {
                    **col,
                    "name": columns[col["name"]],
                    "description": SOURCE_INFO[name][1][col["name"]],
                }
                for col in original["columns"]
            ],
            "primary_key": [columns[col] for col in original["primary_key"]],
            "unique_constraints": [
                [columns[col] for col in group]
                for group in original["unique_constraints"]
            ],
            "foreign_keys": [
                {
                    "columns": [columns[col] for col in fk["columns"]],
                    "referred_table": table_names[fk["referred_table"]],
                    "referred_columns": [
                        column_names[fk["referred_table"]][col]
                        for col in fk["referred_columns"]
                    ],
                }
                for fk in original["foreign_keys"]
            ],
        }
        if decoys and name in DECOYS:
            decoy, sql_type, description = DECOYS[name]
            if decoy in columns.values():
                raise ValueError("Decoy column collides with an alias.")
            out["columns"].append(
                {
                    "name": decoy,
                    "type": sql_type,
                    "nullable": False,
                    "description": description,
                }
            )
        records = []
        for row in rows[name]:
            if set(row) != set(columns):
                raise ValueError("Unexpected canonical row shape.")
            record = {new: row[old] for old, new in columns.items()}
            if decoys and name in DECOYS:
                record[DECOYS[name][0]] = decoy_value(name, row)
            records.append(record)
        out["row_count"] = len(records)
        for col in out["columns"]:
            values = [row[col["name"]] for row in records]
            col["null_count"] = values.count(None)
            col["distinct_count"] = len(
                {value for value in values if value is not None}
            )
        # Intentionally avoid preserving the original column order as a hint.
        out["columns"].sort(key=lambda col: col["name"])
        result_tables.append(out)
        output[out["name"]] = records
    result_tables.sort(key=lambda table: table["name"])
    return {"dialect": "mysql", "tables": result_tables}, output


def financial_observations(rows, table_names, column_names):
    """Observed source aggregates, with variant identifiers rather than answers."""
    payment_totals = {}
    for row in rows["tbl_prk_pmt"]:
        key = row["vio_ref"]
        payment_totals[key] = payment_totals.get(key, Decimal(0)) + row["pmt_amt"]
    groups = {}
    for row in rows["tbl_prk_vio"]:
        group = groups.setdefault(
            row["stat_cd"],
            {
                "count": 0,
                "assessed_dollars": Decimal(0),
                "adjustment_dollars": Decimal(0),
                "posted_payments_dollars": Decimal(0),
            },
        )
        group["count"] += 1
        group["assessed_dollars"] += row["ass_amt"]
        group["adjustment_dollars"] += row["adj_amt"]
        group["posted_payments_dollars"] += payment_totals.get(
            row["vio_no"], Decimal(0)
        )
    return {
        "grouped_by": {
            "table": table_names["tbl_prk_vio"],
            "column": column_names["tbl_prk_vio"]["stat_cd"],
        },
        "groups": [
            {
                "observed_code": code,
                "count": group["count"],
                **{key: str(value) for key, value in group.items() if key != "count"},
            }
            for code, group in sorted(groups.items())
        ],
    }


def build_scenario(name, canonical_rows):
    """Build exactly the evidence shared by all conditions; never read reference plan."""
    table_names, column_names = aliases(name)
    canonical = copy.deepcopy(canonical_rows)
    decoys = name == "parking_decoys_v1"
    if decoys:
        for row in canonical["tbl_prk_veh"]:
            row["plate_txt"] = f" {row['plate_txt'].lower()} "
    source, rows = rename_source(
        read("tests/fixtures/parking/legacypark.json"),
        canonical,
        table_names,
        column_names,
        decoys=decoys,
    )
    target = read("tests/fixtures/parking/parkflow.json")
    target["dialect"] = "postgresql"
    rules = validate_clarifications(
        read("examples/parking/clarifications/business_rules_v1.json"),
        scenario=RULE_SCENARIO,
    )
    evidence = {
        "version": "scenario_evidence_v1",
        "scenario": name,
        "synthetic": True,
        "source": source,
        "target": target,
        "approved_business_requirements": rules,
        "scope_note": "Same approved parking semantics; only source identifiers and sample data vary.",
        "financial_observations": financial_observations(
            canonical, table_names, column_names
        ),
    }
    return Scenario(
        name=name,
        seed=SPECS[name]["seed"],
        table_names=table_names,
        column_names=column_names,
        evidence=evidence,
        canonical_rows=canonical,
        source_rows=rows,
        source_snapshot_sha256=digest(rows),
    )


def generate_scenario(name):
    # Import fixture-generation dependencies only for full-sized scenarios.
    from examples.parking.fixtures.generate import generate

    return build_scenario(name, generate(seed=SPECS[name]["seed"], scale=1))

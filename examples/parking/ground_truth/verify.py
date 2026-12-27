"""Independent verification of the synthetic parking migration."""

import json
from pathlib import Path

from sqlalchemy import text

ROOT = Path(__file__).resolve().parent


def verify_parking(conn):
    baseline = json.loads((ROOT / "seed_42_scale_1.json").read_text())

    expected_counts = {
        "account_holders": 1000,
        "registered_vehicles": 1500,
        "citations": 3500,
        "transactions": 2500,
        "parking_passes": 1500,
    }

    counts = {}
    errors = []

    for table, expected in expected_counts.items():
        actual = conn.scalar(text(f"SELECT COUNT(*) FROM {table}"))

        counts[table] = actual

        if actual != expected:
            errors.append(f"Record count mismatch: {table}")

    totals = dict(
        conn.execute(
            text("""
        SELECT
            SUM(original_fine_cents) AS assessed,
            SUM(adjustment_cents) AS adjustments,
            (
                SELECT SUM(amount_cents)
                FROM transactions
            ) AS payments,
            SUM(outstanding_balance_cents) AS outstanding
        FROM citations
    """)
        )
        .mappings()
        .one()
    )

    totals = {key: int(value or 0) for key, value in totals.items()}

    differences = {
        key: value - baseline["financial_totals_cents"][key]
        for key, value in totals.items()
    }

    if any(differences.values()):
        errors.append("Financial reconciliation failed.")

    statuses = dict(
        conn.execute(
            text("""
        SELECT citation_status, COUNT(*)
        FROM citations
        GROUP BY citation_status
    """)
        ).all()
    )

    if statuses != baseline["citation_status_counts"]:
        errors.append("Citation status counts differ.")

    invalid = conn.scalar(
        text("""
        SELECT COUNT(*)
        FROM (
            SELECT
                c.citation_id,
                c.citation_status,
                c.original_fine_cents,
                c.adjustment_cents,
                c.outstanding_balance_cents,
                COALESCE(SUM(t.amount_cents), 0) AS paid
            FROM citations c
            LEFT JOIN transactions t
                ON t.citation_id = c.citation_id
            GROUP BY
                c.citation_id,
                c.citation_status,
                c.original_fine_cents,
                c.adjustment_cents,
                c.outstanding_balance_cents
        ) AS checks
        WHERE adjustment_cents > original_fine_cents
           OR outstanding_balance_cents <>
              original_fine_cents - adjustment_cents - paid
           OR (
               citation_status = 'open'
               AND outstanding_balance_cents <= 0
           )
           OR (
               citation_status = 'paid'
               AND (
                   outstanding_balance_cents <> 0
                   OR paid <= 0
               )
           )
           OR (
               citation_status = 'void'
               AND (
                   adjustment_cents <> original_fine_cents
                   OR paid <> 0
               )
           )
    """)
    )

    if invalid:
        errors.append("Invalid citation balances or statuses.")

    return {
        "passed": not errors,
        "table_counts": counts,
        "financial_totals_cents": totals,
        "financial_differences_cents": differences,
        "citation_status_counts": statuses,
        "invalid_citations": invalid,
        "errors": errors,
    }

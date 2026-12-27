"""Read-only aggregate evidence for the synthetic parking scenario."""

from sqlalchemy import text


def profile_financial_relationships(engine):
    if engine.dialect.name != "mysql":
        raise ValueError("Expected the fictional MySQL source.")

    query = text("""
        SELECT
            v.stat_cd AS status_code,
            COUNT(*) AS citation_count,
            SUM(v.ass_amt) AS assessed_total,
            SUM(v.adj_amt) AS adjustment_total,
            SUM(COALESCE(p.total_paid, 0)) AS payment_total,
            SUM(CASE
                WHEN COALESCE(p.payment_count, 0) = 0
                THEN 1 ELSE 0
            END) AS citations_without_payments,
            SUM(CASE
                WHEN COALESCE(p.payment_count, 0) > 1
                THEN 1 ELSE 0
            END) AS citations_with_multiple_payments,
            SUM(CASE
                WHEN v.ass_amt = v.adj_amt
                THEN 1 ELSE 0
            END) AS fully_adjusted_citations
        FROM tbl_prk_vio v
        LEFT JOIN (
            SELECT
                vio_ref,
                SUM(pmt_amt) AS total_paid,
                COUNT(*) AS payment_count
            FROM tbl_prk_pmt
            GROUP BY vio_ref
        ) p ON p.vio_ref = v.vio_no
        GROUP BY v.stat_cd
        ORDER BY v.stat_cd
    """)

    with engine.connect() as conn:
        conn.exec_driver_sql("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")

        try:
            rows = conn.execute(query).mappings().all()

            groups = [
                {
                    "status_code": int(row["status_code"]),
                    "citation_count": int(row["citation_count"]),
                    "assessed_total": str(row["assessed_total"]),
                    "adjustment_total": str(row["adjustment_total"]),
                    "payment_total": str(row["payment_total"]),
                    "citations_without_payments": int(
                        row["citations_without_payments"]
                    ),
                    "citations_with_multiple_payments": int(
                        row["citations_with_multiple_payments"]
                    ),
                    "fully_adjusted_citations": int(row["fully_adjusted_citations"]),
                }
                for row in rows
            ]

            return {
                "profile_version": "1.0",
                "scenario": "synthetic_parking",
                "evidence_type": "observed_aggregates",
                "grouped_by": "tbl_prk_vio.stat_cd",
                "groups": groups,
                "currency_unit": "unconfirmed",
                "status_meanings": "unconfirmed",
            }

        finally:
            conn.rollback()

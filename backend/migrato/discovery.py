"""Read-only discovery of relational database schemas and basic profiles."""

from sqlalchemy import MetaData, Table, func, inspect, select

MAX_TABLES = 50
MAX_COLUMNS_PER_TABLE = 100


def discover_database(engine, *, profile=True):
    """Return structured metadata without exposing row values."""
    inspector = inspect(engine)
    table_names = sorted(inspector.get_table_names())

    if len(table_names) > MAX_TABLES:
        raise ValueError("Database exceeds the table discovery limit.")

    result = {
        "dialect": engine.dialect.name,
        "table_count": len(table_names),
        "tables": [],
    }

    # No INSERT, UPDATE, DELETE, DDL, or raw generated SQL.
    with engine.connect() as conn:
        for name in table_names:
            columns = inspector.get_columns(name)

            if len(columns) > MAX_COLUMNS_PER_TABLE:
                raise ValueError(f"Table {name} exceeds the column discovery limit.")

            table = Table(name, MetaData(), autoload_with=conn)

            row_count = None
            if profile:
                row_count = conn.scalar(select(func.count()).select_from(table))

            column_results = []

            for column in columns:
                column_name = column["name"]

                item = {
                    "name": column_name,
                    "type": str(column["type"]),
                    "nullable": column["nullable"],
                }

                if profile:
                    field = table.c[column_name]

                    non_null = conn.scalar(select(func.count(field)))

                    distinct = conn.scalar(select(func.count(func.distinct(field))))

                    item["null_count"] = row_count - non_null
                    item["distinct_count"] = distinct

                column_results.append(item)

            primary_key = inspector.get_pk_constraint(name)
            foreign_keys = inspector.get_foreign_keys(name)
            unique_constraints = inspector.get_unique_constraints(name)

            result["tables"].append(
                {
                    "name": name,
                    "row_count": row_count,
                    "columns": column_results,
                    "primary_key": (primary_key.get("constrained_columns") or []),
                    "foreign_keys": [
                        {
                            "columns": fk.get("constrained_columns") or [],
                            "referred_table": fk.get("referred_table"),
                            "referred_columns": (fk.get("referred_columns") or []),
                        }
                        for fk in foreign_keys
                    ],
                    "unique_constraints": [
                        constraint.get("column_names") or []
                        for constraint in unique_constraints
                    ],
                }
            )

    return result

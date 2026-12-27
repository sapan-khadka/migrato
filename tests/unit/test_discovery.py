from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
)

from backend.migrato.discovery import discover_database


def build_database():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    metadata = MetaData()

    accounts = Table(
        "accounts",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("name", String, nullable=True),
    )

    vehicles = Table(
        "vehicles",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("account_id", Integer, ForeignKey("accounts.id")),
    )

    metadata.create_all(engine)

    with engine.begin() as conn:
        conn.execute(
            accounts.insert(),
            [
                {"id": 1, "name": "Example"},
                {"id": 2, "name": None},
            ],
        )
        conn.execute(
            vehicles.insert(),
            [
                {"id": 10, "account_id": 1},
            ],
        )

    return engine


def test_discovers_tables():
    engine = build_database()
    try:
        result = discover_database(engine)

        assert result["dialect"] == "sqlite"
        assert result["table_count"] == 2
        assert [table["name"] for table in result["tables"]] == [
            "accounts",
            "vehicles",
        ]
    finally:
        engine.dispose()


def test_discovers_columns_and_profiles():
    engine = build_database()
    try:
        result = discover_database(engine)
        accounts = result["tables"][0]

        assert accounts["row_count"] == 2
        assert accounts["primary_key"] == ["id"]

        name = next(col for col in accounts["columns"] if col["name"] == "name")

        assert name["null_count"] == 1
        assert name["distinct_count"] == 1
    finally:
        engine.dispose()


def test_discovers_relationships():
    engine = build_database()
    try:
        result = discover_database(engine)
        vehicles = result["tables"][1]

        foreign_key = vehicles["foreign_keys"][0]

        assert foreign_key["columns"] == ["account_id"]
        assert foreign_key["referred_table"] == "accounts"
        assert foreign_key["referred_columns"] == ["id"]
    finally:
        engine.dispose()


def test_metadata_only_discovery():
    engine = build_database()
    try:
        result = discover_database(engine, profile=False)

        assert result["tables"][0]["row_count"] is None
        assert "null_count" not in result["tables"][0]["columns"][0]
        assert "distinct_count" not in result["tables"][0]["columns"][0]
    finally:
        engine.dispose()

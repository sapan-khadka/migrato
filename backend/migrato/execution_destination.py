"""Fixed, restricted connection boundary for the local execution demonstration."""

import os
import stat

from dotenv import dotenv_values
from sqlalchemy import URL, create_engine, text

from backend.migrato.api.live_ai import TARGET_COLUMNS
from backend.migrato.connections import ROOT

HOST = "127.0.0.1"
PORT = 15435
DATABASE = "migrato_execution"
WRITER = "execution_writer"
SCHEMA = "public"
WRITER_CONFIG = ROOT / "artifacts" / "execution" / "writer.env"
CONFIG_FIELDS = {
    "EXECUTION_HOST": HOST,
    "EXECUTION_PORT": str(PORT),
    "EXECUTION_DATABASE": DATABASE,
    "EXECUTION_USER": WRITER,
}


def destination_label():
    return {
        "host": HOST,
        "port": PORT,
        "database": DATABASE,
        "user": WRITER,
        "schema": SCHEMA,
    }


def read_writer_config():
    # Read only the dedicated writer file, never the container owner credentials.
    # O_NOFOLLOW and fstat apply to the actual opened file.
    if any(path.is_symlink() for path in (WRITER_CONFIG, *WRITER_CONFIG.parents)):
        raise ValueError("Unsupported execution configuration path.")
    fd = os.open(WRITER_CONFIG, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "r", encoding="utf-8") as handle:
        info = os.fstat(handle.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_uid != os.getuid()
            or info.st_size > 4096
        ):
            raise ValueError("Unsafe execution configuration.")
        config = dotenv_values(stream=handle, interpolate=False)
    if (
        set(config) != set(CONFIG_FIELDS) | {"EXECUTION_PASSWORD"}
        or any(config[key] != value for key, value in CONFIG_FIELDS.items())
        or not config["EXECUTION_PASSWORD"]
    ):
        raise ValueError("Unsupported execution configuration.")
    return config


def create_execution_engines():
    config = read_writer_config()
    source_config = dotenv_values(ROOT / ".env", interpolate=False)
    if (
        source_config.get("MYSQL_PORT") != "3307"
        or source_config.get("MYSQL_DATABASE") != "legacy_parking"
        or not source_config.get("MYSQL_READER_USER")
        or not source_config.get("MYSQL_READER_PASSWORD")
    ):
        raise ValueError("Unsupported source configuration.")
    source = create_engine(
        URL.create(
            "mysql+pymysql",
            username=source_config["MYSQL_READER_USER"],
            password=source_config["MYSQL_READER_PASSWORD"],
            host=HOST,
            port=3307,
            database="legacy_parking",
        ),
        hide_parameters=True,
        pool_pre_ping=True,
    )
    try:
        target = create_engine(
            URL.create(
                "postgresql+psycopg",
                username=WRITER,
                password=config["EXECUTION_PASSWORD"],
                host=HOST,
                port=PORT,
                database=DATABASE,
            ),
            hide_parameters=True,
            pool_pre_ping=True,
        )
    except Exception:
        source.dispose()
        raise
    return source, target


def verify_engine_urls(source, target):
    for engine, dialect, database, port in (
        (source, "mysql", "legacy_parking", 3307),
        (target, "postgresql", DATABASE, PORT),
    ):
        if (
            engine.dialect.name != dialect
            or engine.url.host != HOST
            or engine.url.database != database
            or engine.url.port != port
        ):
            raise ValueError("Unsupported local execution database.")
    if target.url.username != WRITER:
        raise ValueError("Unsupported execution role.")


IDENTITY_SQL = """
SELECT current_database() AS database, current_user AS username,
       session_user AS session_username, current_schema() AS schema,
       d.oid::text AS database_oid, r.oid::text AS role_oid,
       extract(epoch FROM pg_postmaster_start_time())::text AS server_started,
       (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication
        OR r.rolbypassrls OR r.rolinherit OR NOT r.rolcanlogin
        OR EXISTS (SELECT 1 FROM pg_auth_members m WHERE m.member = r.oid)
        OR d.datdba = r.oid
        OR has_database_privilege(current_user, current_database(), 'CREATE')
        OR has_database_privilege(current_user, current_database(), 'TEMP')
        OR has_schema_privilege(current_user, 'public', 'CREATE')
        OR NOT has_schema_privilege(current_user, 'public', 'USAGE')
       ) AS unsafe_role
FROM pg_database d, pg_roles r
WHERE d.datname = current_database() AND r.rolname = current_user
"""

TABLES_SQL = """
SELECT c.relname AS name, c.oid::text AS table_oid,
       (c.relkind <> 'r' OR c.relispartition OR c.relrowsecurity
        OR c.relowner = (SELECT oid FROM pg_roles WHERE rolname = current_user)
        OR NOT has_table_privilege(current_user, c.oid, 'SELECT')
        OR NOT has_table_privilege(current_user, c.oid, 'INSERT')
        OR has_table_privilege(current_user, c.oid,
                               'UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')
        OR has_table_privilege(current_user, c.oid,
                               'SELECT WITH GRANT OPTION,INSERT WITH GRANT OPTION')
        OR has_any_column_privilege(current_user, c.oid, 'UPDATE,REFERENCES')
        OR EXISTS (SELECT 1 FROM pg_trigger t
                   WHERE t.tgrelid = c.oid AND NOT t.tgisinternal)
        OR EXISTS (SELECT 1 FROM pg_rewrite w WHERE w.ev_class = c.oid)
        OR EXISTS (SELECT 1 FROM pg_inherits i
                   WHERE i.inhrelid = c.oid OR i.inhparent = c.oid)
       ) AS unsafe_table
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind IN ('r','p','v','m','f','S')
ORDER BY c.relname
"""


def check_identity(identity, tables):
    if (
        identity["database"] != DATABASE
        or identity["username"] != WRITER
        or identity["session_username"] != WRITER
        or identity["schema"] != SCHEMA
        or identity["unsafe_role"] is not False
        or len(tables) != len(TARGET_COLUMNS)
        or {table["name"] for table in tables} != set(TARGET_COLUMNS)
        or any(table["unsafe_table"] is not False for table in tables)
    ):
        raise ValueError("Execution destination or writer boundary rejected.")
    result = {
        **destination_label(),
        "database_oid": identity["database_oid"],
        "role_oid": identity["role_oid"],
        "server_started": identity["server_started"],
        "table_oids": {item["name"]: item["table_oid"] for item in tables},
    }
    return result


COUNT_QUERIES = {
    "account_holders": "SELECT COUNT(*) FROM public.account_holders",
    "registered_vehicles": "SELECT COUNT(*) FROM public.registered_vehicles",
    "citations": "SELECT COUNT(*) FROM public.citations",
    "parking_passes": "SELECT COUNT(*) FROM public.parking_passes",
    "transactions": "SELECT COUNT(*) FROM public.transactions",
}


def read_destination_state(engine):
    """Check actual database and restricted role, count all tables read-only."""
    with engine.connect() as conn:
        conn.exec_driver_sql(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
        )
        try:
            identity = conn.execute(text(IDENTITY_SQL)).mappings().one()
            tables = conn.execute(text(TABLES_SQL)).mappings().all()
            destination = check_identity(identity, tables)
            # Queries are fixed, schema-qualified, and do not accept identifiers.
            counts = {
                name: conn.scalar(text(query)) for name, query in COUNT_QUERIES.items()
            }
            if any(type(count) is not int or count < 0 for count in counts.values()):
                raise ValueError("Invalid execution destination counts.")
            return destination, counts
        finally:
            conn.rollback()

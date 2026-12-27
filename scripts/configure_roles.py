"""Configure restricted roles for the local synthetic databases."""

import re
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import URL, create_engine, text

ROOT = Path(__file__).resolve().parents[1]
config = dotenv_values(ROOT / ".env")


def identifier(value):
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", value):
        raise ValueError("Invalid database identifier.")
    return value


def password(key):
    value = config[key]

    if not re.fullmatch(r"[a-f0-9]{48}", value):
        raise ValueError("Unexpected password format.")

    return value


def configure_mysql():
    database = identifier(config["MYSQL_DATABASE"])
    username = identifier(config["MYSQL_READER_USER"])
    secret = password("MYSQL_READER_PASSWORD")

    engine = create_engine(
        URL.create(
            "mysql+pymysql",
            username="root",
            password=config["MYSQL_ROOT_PASSWORD"],
            host="127.0.0.1",
            port=int(config["MYSQL_PORT"]),
            database=database,
        ),
        isolation_level="AUTOCOMMIT",
        hide_parameters=True,
    )

    try:
        with engine.connect() as conn:
            conn.execute(
                text(
                    f"CREATE USER IF NOT EXISTS '{username}'@'%' IDENTIFIED BY :password"
                ),
                {"password": secret},
            )

            conn.exec_driver_sql(f"GRANT SELECT ON `{database}`.* TO '{username}'@'%%'")

        print("MySQL: SELECT-only reader created.")

    finally:
        engine.dispose()


def configure_postgres():
    database = identifier(config["POSTGRES_DB"])
    username = identifier(config["POSTGRES_WRITER_USER"])
    secret = password("POSTGRES_WRITER_PASSWORD")

    engine = create_engine(
        URL.create(
            "postgresql+psycopg",
            username=config["POSTGRES_USER"],
            password=config["POSTGRES_PASSWORD"],
            host="127.0.0.1",
            port=int(config["POSTGRES_PORT"]),
            database=database,
        ),
        hide_parameters=True,
    )

    try:
        with engine.begin() as conn:
            # Password is restricted to generated hexadecimal text.
            conn.exec_driver_sql(
                f'CREATE ROLE "{username}" LOGIN '
                f"PASSWORD '{secret}' "
                "NOSUPERUSER NOCREATEDB NOCREATEROLE"
            )

            conn.exec_driver_sql(
                f'GRANT CONNECT ON DATABASE "{database}" TO "{username}"'
            )

            conn.exec_driver_sql(f'GRANT USAGE ON SCHEMA public TO "{username}"')

            conn.exec_driver_sql(
                f'GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA public TO "{username}"'
            )

        print("PostgreSQL: restricted writer created.")

    finally:
        engine.dispose()


if __name__ == "__main__":
    configure_mysql()
    configure_postgres()

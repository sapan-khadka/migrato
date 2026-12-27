"""Restricted database connections for local migrations."""

from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import URL, create_engine

ROOT = Path(__file__).resolve().parents[2]


def create_migration_engines():
    config = dotenv_values(ROOT / ".env")

    source = create_engine(
        URL.create(
            "mysql+pymysql",
            username=config["MYSQL_READER_USER"],
            password=config["MYSQL_READER_PASSWORD"],
            host="127.0.0.1",
            port=int(config["MYSQL_PORT"]),
            database=config["MYSQL_DATABASE"],
        ),
        hide_parameters=True,
        pool_pre_ping=True,
    )

    target = create_engine(
        URL.create(
            "postgresql+psycopg",
            username=config["POSTGRES_WRITER_USER"],
            password=config["POSTGRES_WRITER_PASSWORD"],
            host="127.0.0.1",
            port=int(config["POSTGRES_PORT"]),
            database=config["POSTGRES_DB"],
        ),
        hide_parameters=True,
        pool_pre_ping=True,
    )

    return source, target

import os
from functools import lru_cache
from threading import Lock

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.pool import NullPool, QueuePool

_engine_lock = Lock()


def database_engine(database_url: str) -> Engine:
    with _engine_lock:
        return _database_engine(database_url, os.getenv("VERCEL") != "1")


@lru_cache(maxsize=4)
def _database_engine(database_url: str, process_pool: bool) -> Engine:
    url = make_url(database_url)
    if url.drivername not in {"postgres", "postgresql", "postgresql+psycopg"}:
        raise ArgumentError("Expected a PostgreSQL connection URL.")
    if (url.host or "").lower() in {"host", "pooler_host"}:
        raise ArgumentError("Replace the example PostgreSQL connection URL.")

    pool_options = (
        {"poolclass": QueuePool, "pool_size": 1, "max_overflow": 0, "pool_pre_ping": True}
        if process_pool else {"poolclass": NullPool}
    )
    return create_engine(
        url.set(drivername="postgresql+psycopg"),
        connect_args={"connect_timeout": 12 if process_pool else 5, "prepare_threshold": None},
        **pool_options,
    )


def configured_database() -> Engine:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise ArgumentError("DATABASE_URL is required.")
    try:
        return database_engine(database_url)
    except ValueError:
        raise ArgumentError("Invalid PostgreSQL connection URL.") from None


def check_database(database_url: str) -> None:
    with database_engine(database_url).begin() as connection:
        connection.execute(text("SET LOCAL statement_timeout = '3s'"))
        connection.execute(text("SELECT 1")).scalar_one()


def migrate(database_url: str) -> None:
    from api.models import metadata

    with database_engine(database_url).begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(284180132109)"))
        metadata.create_all(connection)
        connection.execute(text(
            "ALTER TABLE generation_runs ADD COLUMN IF NOT EXISTS "
            "stage_history jsonb NOT NULL DEFAULT '[]'::jsonb"
        ))

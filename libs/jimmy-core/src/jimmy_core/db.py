"""Postgres (Aurora) connections for services running inside the VPC."""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .settings import get_json_secret, get_settings


def conninfo() -> str:
    settings = get_settings()
    secret = get_json_secret(settings.db_secret_arn)
    return psycopg.conninfo.make_conninfo(
        host=settings.db_host,
        port=settings.db_port,
        dbname=settings.db_name,
        user=secret["username"],
        password=secret["password"],
        sslmode="require",
        connect_timeout=30,
    )


def wait_until_ready(attempts: int = 10) -> None:
    """Aurora Serverless can be paused (scale to zero); the first connection wakes it, which takes a few seconds."""
    for attempt in range(attempts):
        try:
            with psycopg.connect(conninfo()) as conn:
                conn.execute("SELECT 1")
            return
        except psycopg.OperationalError:
            if attempt == attempts - 1:
                raise
            time.sleep(min(5 * (attempt + 1), 20))


@cache
def pool() -> ConnectionPool:
    wait_until_ready()
    return ConnectionPool(conninfo(), min_size=1, max_size=8, kwargs={"row_factory": dict_row}, open=True)


@contextmanager
def connection() -> Iterator[psycopg.Connection]:
    """A pooled connection; commits on success, rolls back on error."""
    with pool().connection() as conn:
        yield conn

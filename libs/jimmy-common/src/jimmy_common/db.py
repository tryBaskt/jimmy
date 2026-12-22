"""Postgres connections and migrations."""

import json
import os
import re
from pathlib import Path

import boto3
import psycopg
from psycopg.rows import dict_row

from jimmy_common import data_api

# A statement, up to its semicolon. Semicolons inside text and comments don't count.
STATEMENT = re.compile(r"(?:'[^']*'|--[^\n]*|[^;'])+")


def connect() -> psycopg.Connection | data_api.Connection:
    """Open a connection. Host and database name come from the standard PGHOST and PGDATABASE variables.

    One connection per request, with no pool: an open connection would stop Aurora from pausing when idle.
    The login is read each time because RDS changes the password every 7 days.
    Lambdas have DB_CLUSTER_ARN instead of a host, and use the Data API.
    """
    if "DB_CLUSTER_ARN" in os.environ:
        return data_api.Connection()
    login = {}
    if secret := os.environ.get("DB_SECRET_ARN"):
        value = json.loads(boto3.client("secretsmanager").get_secret_value(SecretId=secret)["SecretString"])
        login = {"user": value["username"], "password": value["password"]}
    # Aurora takes about 15 seconds to wake up after a pause
    return psycopg.connect(**login, connect_timeout=60, row_factory=dict_row)


def migrate(service: str, folder: Path) -> None:
    """Run the service's .sql files that haven't run yet, in name order. All or nothing."""
    with connect() as db:
        # Only one task at a time; released when the transaction ends
        db.execute("SELECT pg_advisory_xact_lock(hashtext('migrations'))")
        db.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " service text, file text, applied_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (service, file))"
        )
        done = {row["file"] for row in db.execute("SELECT file FROM schema_migrations WHERE service = %s", (service,))}
        for path in sorted(folder.glob("*.sql")):
            if path.name not in done:
                for statement in _split(path.read_text()):
                    db.execute(statement)
                db.execute("INSERT INTO schema_migrations (service, file) VALUES (%s, %s)", (service, path.name))


def _split(sql: str) -> list[str]:
    """The file's statements: the Data API only takes one at a time. It can't split functions written with $$."""
    return [part for part in STATEMENT.findall(sql) if re.sub(r"--[^\n]*", "", part).strip()]

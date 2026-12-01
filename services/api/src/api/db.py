"""
Aurora via the RDS Data API: no VPC or connection pool needed in Lambda, and it wakes a paused
(scale-to-zero) cluster on demand.
"""

import json
import os
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

import boto3

_client = boto3.client("rds-data")
_ARGS = {
    "resourceArn": os.environ.get("DB_CLUSTER_ARN", ""),
    "secretArn": os.environ.get("DB_SECRET_ARN", ""),
    "database": os.environ.get("DB_NAME", "jimmy"),
}
MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def _param(name: str, value: Any) -> dict:
    if value is None:
        return {"name": name, "value": {"isNull": True}}
    if isinstance(value, bool):
        return {"name": name, "value": {"booleanValue": value}}
    if isinstance(value, int):
        return {"name": name, "value": {"longValue": value}}
    if isinstance(value, (date, datetime)):
        return {"name": name, "value": {"stringValue": value.isoformat()}}
    if isinstance(value, (dict, list)):
        return {"name": name, "value": {"stringValue": json.dumps(value)}, "typeHint": "JSON"}
    return {"name": name, "value": {"stringValue": str(value)}}


def execute(sql: str, params: dict[str, Any] | None = None) -> list[dict]:
    """Runs one statement and returns rows as dicts. Retries while a paused cluster resumes."""
    parameters = [_param(k, v) for k, v in (params or {}).items()]
    for attempt in range(8):
        try:
            response = _client.execute_statement(
                **_ARGS, sql=sql, parameters=parameters, formatRecordsAs="JSON", includeResultMetadata=False
            )
            return json.loads(response.get("formattedRecords") or "[]")
        except _client.exceptions.DatabaseResumingException:
            time.sleep(min(2 + attempt * 3, 15))
    raise RuntimeError("The database did not resume in time.")


_migrated = False


def migrate() -> None:
    """Applies every service's schema once per Lambda container (every statement is idempotent).

    Files are packaged as migrations/<service>/<NNN>.sql and applied service by service, in name order."""
    global _migrated
    if _migrated:
        return
    for path in sorted(MIGRATIONS_DIR.glob("*/*.sql")):
        lines = [line for line in path.read_text().splitlines() if not line.strip().startswith("--")]
        for statement in "\n".join(lines).split(";"):
            if statement.strip():
                execute(statement.strip())
    _migrated = True

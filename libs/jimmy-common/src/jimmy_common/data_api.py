"""Postgres through Aurora's Data API, for Lambdas, which run outside the private network.

It works like a psycopg connection, as far as Jimmy's code uses one, so the same code runs in the service and in Lambdas.
Everything inside one `with` block is a transaction. The Data API can't take lists: pass one as text, and cast it.
"""

import json
import os
import re
import time
from datetime import UTC, datetime
from typing import Self
from uuid import UUID

import boto3
import psycopg
from botocore.exceptions import ClientError
from psycopg.types.json import Jsonb

# Aurora takes about 15 seconds to wake up after a pause
WAKE_SECONDS = 60
PLACEHOLDER = re.compile(r"%\((\w+)\)s|%s")


class Connection:
    def __init__(self):
        self._client = boto3.client("rds-data")
        self._database = {"resourceArn": os.environ["DB_CLUSTER_ARN"], "secretArn": os.environ["DB_SECRET_ARN"]}

    def __enter__(self) -> Self:
        give_up_at = time.monotonic() + WAKE_SECONDS
        while True:
            try:
                begun = self._client.begin_transaction(**self._database, database=os.environ["PGDATABASE"])
                break
            except ClientError as error:
                if error.response["Error"]["Code"] != "DatabaseResumingException" or time.monotonic() > give_up_at:
                    raise
                time.sleep(3)
        self._transaction = {**self._database, "transactionId": begun["transactionId"]}
        return self

    def __exit__(self, error_type, *_) -> None:
        if error_type:
            self._client.rollback_transaction(**self._transaction)
        else:
            self._client.commit_transaction(**self._transaction)

    def execute(self, sql: str, params: tuple | dict = ()) -> Rows:
        sql, parameters = _convert(sql, params)
        try:
            answer = self._client.execute_statement(
                **self._transaction,
                database=os.environ["PGDATABASE"],
                sql=sql,
                parameters=parameters,
                includeResultMetadata=True,
            )
        except ClientError as error:
            state = re.search(r"SQLState: (\w{5})", error.response["Error"]["Message"])
            if state:  # raise what psycopg would, such as UniqueViolation
                raise psycopg.errors.lookup(state[1])(error.response["Error"]["Message"]) from error
            raise
        columns = answer.get("columnMetadata", [])
        return Rows(
            {column["label"]: _read(field, column["typeName"]) for column, field in zip(columns, record)}
            for record in answer.get("records", [])
        )


class Rows(list):
    def fetchall(self) -> list[dict]:
        return self

    def fetchone(self) -> dict | None:
        return self[0] if self else None


def _convert(sql: str, params: tuple | dict) -> tuple[str, list[dict]]:
    """psycopg's %s and %(name)s to the Data API's :p1 and :name."""
    named = dict(params) if isinstance(params, dict) else {f"p{n}": value for n, value in enumerate(params, 1)}
    numbers = iter(range(1, len(named) + 1))
    sql = PLACEHOLDER.sub(lambda match: f":{match[1]}" if match[1] else f":p{next(numbers)}", sql)
    return sql, [_parameter(name, value) for name, value in named.items()]


def _parameter(name: str, value) -> dict:
    match value:
        case None:
            return {"name": name, "value": {"isNull": True}}
        case bool():
            return {"name": name, "value": {"booleanValue": value}}
        case int():
            return {"name": name, "value": {"longValue": value}}
        case float():
            return {"name": name, "value": {"doubleValue": value}}
        case bytes():
            return {"name": name, "value": {"blobValue": value}}
        case UUID():
            return {"name": name, "value": {"stringValue": str(value)}, "typeHint": "UUID"}
        case Jsonb():
            return {"name": name, "value": {"stringValue": json.dumps(value.obj)}, "typeHint": "JSON"}
        case str():
            return {"name": name, "value": {"stringValue": value}}
    raise TypeError(f"The Data API can't take a {type(value).__name__}")


def _read(field: dict, type_name: str):
    if field.get("isNull"):
        return None
    [value] = field.values()
    match type_name:
        case "uuid":
            return UUID(value)
        case "json" | "jsonb":
            return json.loads(value)
        case "timestamptz":  # comes in UTC, without saying so
            moment = datetime.fromisoformat(value)
            return moment if moment.tzinfo else moment.replace(tzinfo=UTC)
    return value

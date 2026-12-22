"""Stands in for Aurora's Data API, on the test Postgres. As strict as the real one: every text is text, so SQL has to cast
it, and values come back in the Data API's own shapes."""

import json
import re
from uuid import UUID, uuid4

import psycopg
from botocore.exceptions import ClientError

CASTS = {"UUID": "uuid", "JSON": "jsonb"}


class FakeDataApi:
    def __init__(self):
        self.open, self.resuming = {}, 0

    def begin_transaction(self, resourceArn, secretArn, database):
        if self.resuming:
            self.resuming -= 1
            raise ClientError({"Error": {"Code": "DatabaseResumingException", "Message": "Waking"}}, "BeginTransaction")
        id = str(uuid4())
        self.open[id] = psycopg.connect(options="-c timezone=UTC")
        return {"transactionId": id}

    def commit_transaction(self, resourceArn, secretArn, transactionId):
        conn = self.open.pop(transactionId)
        conn.commit()
        conn.close()

    def rollback_transaction(self, resourceArn, secretArn, transactionId):
        self.open.pop(transactionId).close()

    def execute_statement(
        self, resourceArn, secretArn, transactionId, database, sql, parameters, includeResultMetadata
    ):
        values = {}
        for parameter in parameters:
            name = parameter["name"]
            [(kind, value)] = parameter["value"].items()
            values[name] = None if kind == "isNull" else value
            cast = CASTS.get(parameter.get("typeHint"), "text" if kind == "stringValue" else None)
            sql = re.sub(rf"(?<!:):{name}\b", f"%({name})s" + (f"::{cast}" if cast else ""), sql)
        try:
            rows = self.open[transactionId].execute(sql, values)
        except psycopg.Error as error:
            message = f"ERROR: {error}; SQLState: {error.sqlstate}"
            raise ClientError({"Error": {"Code": "DatabaseErrorException", "Message": message}}, "ExecuteStatement")
        if not rows.description:
            return {"numberOfRecordsUpdated": rows.rowcount}
        names = {
            type.oid: type.name
            for type in (psycopg.adapters.types.get(column.type_code) for column in rows.description)
            if type
        }
        return {
            "columnMetadata": [
                {"label": column.name, "typeName": names.get(column.type_code, "unknown")}
                for column in rows.description
            ],
            "records": [[_field(value) for value in row] for row in rows],
        }


def _field(value):
    match value:
        case None:
            return {"isNull": True}
        case bool():
            return {"booleanValue": value}
        case int():
            return {"longValue": value}
        case float():
            return {"doubleValue": value}
        case bytes():
            return {"blobValue": value}
        case str():
            return {"stringValue": value}
        case UUID():
            return {"stringValue": str(value)}
        case dict() | list():
            return {"stringValue": json.dumps(value)}
    return {"stringValue": value.strftime("%Y-%m-%d %H:%M:%S.%f")}

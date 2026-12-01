"""
HTTP API for the web app (API Gateway HTTP API, Cognito JWT authorizer).

    POST /documents         {filename, content_type}      -> {document_id, upload_url}
    POST /runs              {document_ids: [...]}         -> {run}            (queues profile generation)
    GET  /runs/active                                     -> {run | null}     (an unfinished run, to resume progress)
    GET  /runs/{id}?after=N                               -> {run, events}    (polled while a profile is generated)
    GET  /profile                                         -> {profile | null, updated_at, documents}
"""

import json
import os
import re
import uuid

import boto3
from botocore.exceptions import ClientError

from . import db, feed, gmail_oauth
from .responses import HttpError
from .responses import response as _response

s3 = boto3.client("s3")
sqs = boto3.client("sqs")
BUCKET = os.environ.get("DOCUMENTS_BUCKET", "")
QUEUE_URL = os.environ.get("RUN_QUEUE_URL", "")
URL_TTL = 15 * 60
ALLOWED_TYPES = {"text/csv", "application/pdf", "application/vnd.ms-excel", "application/octet-stream", ""}
UUID = re.compile(r"^[0-9a-f-]{36}$")


def _user_id(event: dict) -> str:
    claims = event.get("requestContext", {}).get("authorizer", {}).get("jwt", {}).get("claims", {})
    user_id = claims.get("sub")
    if not user_id:
        raise HttpError(401, "Not signed in.")
    return user_id


def _body(event: dict) -> dict:
    try:
        return json.loads(event.get("body") or "{}")
    except json.JSONDecodeError as error:
        raise HttpError(400, "Body must be JSON.") from error


def _run_view(row: dict | None) -> dict | None:
    if not row:
        return None
    return {k: row.get(k) for k in ("id", "status", "error", "created_at", "started_at", "finished_at")}


def create_document(user_id: str, body: dict) -> dict:
    filename = str(body.get("filename") or "").strip()
    content_type = str(body.get("content_type") or "")
    if not filename or not re.search(r"\.(csv|pdf)$", filename, re.I):
        raise HttpError(400, "Upload a PDF or CSV file.")
    if content_type not in ALLOWED_TYPES:
        raise HttpError(400, "Unsupported file type.")
    document_id = str(uuid.uuid4())
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename)[-120:]
    key = f"runs/{user_id}/documents/{document_id}/{safe_name}"
    db.execute(
        "INSERT INTO documents (id, user_id, filename, s3_key) VALUES (CAST(:id AS uuid), :user_id, :filename, :key)",
        {"id": document_id, "user_id": user_id, "filename": filename[:255], "key": key},
    )
    url = s3.generate_presigned_url(
        "put_object",
        Params={"Bucket": BUCKET, "Key": key, "ContentType": content_type or "application/octet-stream"},
        ExpiresIn=URL_TTL,
    )
    return {"document_id": document_id, "upload_url": url, "content_type": content_type or "application/octet-stream"}


def create_run(user_id: str, body: dict) -> dict:
    ids = [str(i) for i in body.get("document_ids") or [] if UUID.match(str(i))]
    if not ids:
        raise HttpError(400, "Choose at least one document.")
    owned = db.execute(
        "SELECT id::text AS id, s3_key FROM documents WHERE user_id = :user_id AND run_id IS NULL "
        "AND id::text = ANY(string_to_array(:ids, ','))",
        {"user_id": user_id, "ids": ",".join(ids)},
    )
    if len(owned) != len(ids):
        raise HttpError(400, "Some documents were not found or were already submitted.")
    for doc in owned:  # every file must actually be in S3 before the worker starts
        try:
            s3.head_object(Bucket=BUCKET, Key=doc["s3_key"])
        except ClientError as error:
            raise HttpError(400, "A document has not finished uploading.") from error
    run_id = str(uuid.uuid4())
    db.execute(
        "INSERT INTO runs (id, user_id, status) VALUES (CAST(:id AS uuid), :user_id, 'queued')",
        {"id": run_id, "user_id": user_id},
    )
    db.execute(
        "UPDATE documents SET run_id = CAST(:run_id AS uuid) WHERE user_id = :user_id "
        "AND id::text = ANY(string_to_array(:ids, ','))",
        {"run_id": run_id, "user_id": user_id, "ids": ",".join(ids)},
    )
    db.execute(
        "INSERT INTO run_events (run_id, status, message) VALUES (CAST(:id AS uuid), 'queued', :message)",
        {"id": run_id, "message": f"Received {len(ids)} document{'s' if len(ids) != 1 else ''}"},
    )
    sqs.send_message(QueueUrl=QUEUE_URL, MessageBody=json.dumps({"run_id": run_id, "user_id": user_id}))
    return {"run": _run_view(get_run_row(user_id, run_id))}


def get_run_row(user_id: str, run_id: str) -> dict | None:
    rows = db.execute(
        "SELECT id::text AS id, status, error, created_at, started_at, finished_at FROM runs "
        "WHERE id = CAST(:id AS uuid) AND user_id = :user_id",
        {"id": run_id, "user_id": user_id},
    )
    return rows[0] if rows else None


def get_run(user_id: str, run_id: str, after: int) -> dict:
    if not UUID.match(run_id):
        raise HttpError(404, "Run not found.")
    run = get_run_row(user_id, run_id)
    if not run:
        raise HttpError(404, "Run not found.")
    events = db.execute(
        "SELECT id, status, message, created_at FROM run_events WHERE run_id = CAST(:id AS uuid) AND id > :after "
        "ORDER BY id LIMIT 200",
        {"id": run_id, "after": after},
    )
    return {"run": _run_view(run), "events": events}


def active_run(user_id: str) -> dict:
    rows = db.execute(
        "SELECT id::text AS id, status, error, created_at, started_at, finished_at FROM runs "
        "WHERE user_id = :user_id AND status NOT IN ('succeeded', 'failed') ORDER BY created_at DESC LIMIT 1",
        {"user_id": user_id},
    )
    return {"run": _run_view(rows[0]) if rows else None}


def get_profile(user_id: str) -> dict:
    profiles = db.execute(
        "SELECT data, created_at FROM profiles WHERE user_id = :user_id ORDER BY version DESC LIMIT 1",
        {"user_id": user_id},
    )
    documents = db.execute(
        "SELECT id::text AS id, filename, s3_key, parser, period_start, period_end, uploaded_at FROM documents "
        "WHERE user_id = :user_id AND run_id IS NOT NULL ORDER BY uploaded_at DESC",
        {"user_id": user_id},
    )
    for doc in documents:
        key = doc.pop("s3_key")
        doc["download_url"] = s3.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": BUCKET,
                "Key": key,
                "ResponseContentDisposition": f'attachment; filename="{doc["filename"]}"',
            },
            ExpiresIn=URL_TTL,
        )
    profile = profiles[0] if profiles else None
    data = profile["data"] if profile else None
    if isinstance(data, str):
        data = json.loads(data)
    return {"profile": data, "updated_at": profile["created_at"] if profile else None, "documents": documents}


def handler(event: dict, _context: object) -> dict:
    try:
        db.migrate()
        route = event.get("routeKey", "")
        query = event.get("queryStringParameters") or {}
        if route == "GET /gmail/callback":  # called by Google, so no sign-in token; the state value identifies the user
            return gmail_oauth.callback(query)
        user_id = _user_id(event)
        params = event.get("pathParameters") or {}
        if route == "POST /documents":
            return _response(201, create_document(user_id, _body(event)))
        if route == "POST /runs":
            return _response(201, create_run(user_id, _body(event)))
        if route == "GET /runs/active":
            return _response(200, active_run(user_id))
        if route == "GET /runs/{id}":
            after = int(query.get("after") or 0) if str(query.get("after") or "0").isdigit() else 0
            return _response(200, get_run(user_id, params.get("id", ""), after))
        if route == "GET /profile":
            return _response(200, get_profile(user_id))
        if route == "GET /gmail/connect":
            return _response(200, gmail_oauth.connect(user_id))
        if route == "GET /feed/status":
            return _response(200, feed.status(user_id))
        if route == "POST /feed/refresh":
            return _response(200, feed.refresh(user_id))
        if route == "GET /feed/sync/{id}":
            return _response(200, feed.get_sync(user_id, params.get("id", "")))
        if route == "GET /feed":
            return _response(200, feed.timeline(user_id, query))
        if route == "GET /feed/items/{id}":
            return _response(200, feed.item(user_id, params.get("id", "")))
        raise HttpError(404, "Not found.")
    except HttpError as error:
        return _response(error.status, {"error": str(error)})

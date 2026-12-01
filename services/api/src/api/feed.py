"""
Research feed routes.

GET  /feed/status              connection state, whether a profile exists, the latest sync
POST /feed/refresh             starts a sync (or returns the one already running)
GET  /feed/sync/{id}           sync status and counts (polled while it runs)
GET  /feed?after=<seq,rank>    the next 50 stories in timeline order; ?since_batch=<seq> for only newer batches
GET  /feed/items/{id}          one story with its details, reasons and Gmail link
"""

import json
import os
import re
import uuid

import boto3

from . import db
from .responses import HttpError

sqs = boto3.client("sqs")
PAGE = 50
FIRST_SYNC_DAYS = 183
UUID = re.compile(r"^[0-9a-f-]{36}$")
JSON_FIELDS = ("reasons", "matched", "authors", "key_points", "companies", "industries", "regions", "themes",
               "macro_topics", "call")  # fmt: skip
ACTIVE = "('queued', 'listing', 'screening', 'reading', 'extracting', 'scoring')"
SYNC_COLUMNS = (
    "id::text AS id, status, error, window_start, window_end, emails_listed, research_found, items_scored, "
    "created_at, started_at, finished_at"
)


def _decode(row: dict) -> dict:
    for key in JSON_FIELDS:
        if isinstance(row.get(key), str):
            row[key] = json.loads(row[key])
    return row


def _latest_sync(user_id: str, where: str = "") -> dict | None:
    rows = db.execute(
        f"SELECT {SYNC_COLUMNS} FROM mail_syncs WHERE user_id = :u {where} ORDER BY created_at DESC LIMIT 1",
        {"u": user_id},
    )
    return rows[0] if rows else None


def status(user_id: str) -> dict:
    connection = db.execute("SELECT status, email_address FROM mail_connections WHERE user_id = :u", {"u": user_id})
    has_profile = bool(db.execute("SELECT 1 AS x FROM profiles WHERE user_id = :u LIMIT 1", {"u": user_id}))
    return {
        "connection": connection[0]["status"] if connection else "none",
        "email_address": connection[0]["email_address"] if connection else None,
        "has_profile": has_profile,
        "last_sync": _latest_sync(user_id),
        "last_successful_sync": _latest_sync(user_id, "AND status = 'succeeded'"),
    }


def refresh(user_id: str) -> dict:
    current = status(user_id)
    if not current["has_profile"]:
        raise HttpError(409, "Build your profile first.")
    if current["connection"] != "connected":
        raise HttpError(409, "Connect Gmail first." if current["connection"] == "none" else "Reconnect Gmail.")
    active = _latest_sync(user_id, f"AND status IN {ACTIVE}")
    if active:
        return {"sync": active, "started": False}

    last_ok = current["last_successful_sync"]
    sync_id = str(uuid.uuid4())
    # First sync: 6 months back. Later: since the last successful sync, with a 1-hour overlap (ids are de-duplicated).
    window_start_sql = (
        "CAST(:last_start AS timestamptz) - interval '1 hour'"
        if last_ok
        else f"now() - interval '{FIRST_SYNC_DAYS} days'"
    )
    db.execute(
        f"""
        INSERT INTO mail_syncs (id, user_id, status, window_start, window_end)
        VALUES (CAST(:id AS uuid), :u, 'queued', {window_start_sql}, now())
        """,
        {"id": sync_id, "u": user_id, **({"last_start": last_ok["started_at"]} if last_ok else {})},
    )
    sqs.send_message(
        QueueUrl=os.environ["SYNC_QUEUE_URL"], MessageBody=json.dumps({"sync_id": sync_id, "user_id": user_id})
    )
    return {"sync": get_sync(user_id, sync_id)["sync"], "started": True}


def get_sync(user_id: str, sync_id: str) -> dict:
    if not UUID.match(sync_id):
        raise HttpError(404, "Sync not found.")
    rows = db.execute(
        f"SELECT {SYNC_COLUMNS} FROM mail_syncs WHERE id = CAST(:id AS uuid) AND user_id = :u",
        {"id": sync_id, "u": user_id},
    )
    if not rows:
        raise HttpError(404, "Sync not found.")
    return {"sync": rows[0]}


def timeline(user_id: str, query: dict) -> dict:
    """Stories in timeline order: newest batch first, then by rank (relevance) within the batch."""
    where, params = "f.user_id = :u", {"u": user_id}
    if query.get("since_batch", "").isdigit():
        where += " AND f.batch_seq > :since"
        params["since"] = int(query["since_batch"])
    elif re.fullmatch(r"\d+,\d+", query.get("after", "")):
        seq, rank = (int(x) for x in query["after"].split(","))
        where += " AND (f.batch_seq < :seq OR (f.batch_seq = :seq AND f.batch_rank > :rank))"
        params.update({"seq": seq, "rank": rank})
    rows = db.execute(
        f"""
        SELECT r.id::text AS id, r.title, r.source, r.summary, r.received_at, f.score, f.reasons, f.batch_seq,
          f.batch_rank
        FROM feed_items f JOIN research_items r ON r.id = f.item_id
        WHERE {where}
        ORDER BY f.batch_seq DESC, f.batch_rank ASC
        LIMIT {PAGE + 1}
        """,
        params,
    )
    items = [_decode(r) for r in rows[:PAGE]]
    more = len(rows) > PAGE
    return {
        "items": items,
        "next_cursor": f"{items[-1]['batch_seq']},{items[-1]['batch_rank']}" if more and items else None,
    }


def item(user_id: str, item_id: str) -> dict:
    if not UUID.match(item_id):
        raise HttpError(404, "Not found.")
    rows = db.execute(
        """
        SELECT r.id::text AS id, r.gmail_message_id, r.received_at, r.title, r.source, r.authors, r.doc_type, r.summary,
          r.key_points, r.companies, r.industries, r.regions, r.themes, r.macro_topics, r.call, f.score, f.reasons,
          f.matched
        FROM research_items r LEFT JOIN feed_items f ON f.user_id = r.user_id AND f.item_id = r.id
        WHERE r.id = CAST(:id AS uuid) AND r.user_id = :u
        """,
        {"id": item_id, "u": user_id},
    )
    if not rows:
        raise HttpError(404, "Not found.")
    row = _decode(rows[0])
    row["gmail_url"] = f"https://mail.google.com/mail/u/0/#all/{row.pop('gmail_message_id')}"
    return {"item": row}

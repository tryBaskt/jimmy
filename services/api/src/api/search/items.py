"""The items and passages tables. A PENDING item still has to be split into passages, or changed since it was."""

from itertools import batched
from typing import Literal
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from api import titan
from api.search.passages import Content, Passage

Type = Literal["RESEARCH_PAPER", "NOTE", "WATCHLIST", "PORTFOLIO", "CHAT"]

# The Data API takes up to 4 MB at a time, and a passage with its vector is about 15 KB
AT_ONCE = 50


def save(conn: psycopg.Connection, user_id: str, type: Type, source_id: UUID) -> None:
    """Call this in the same transaction as any change to the item, and `worker.send_waiting` afterwards."""
    # If it's already waiting on the queue, that run picks up this change too
    conn.execute(
        """
        INSERT INTO items (user_id, type, source_id) VALUES (%s, %s, %s)
        ON CONFLICT (type, source_id) DO UPDATE
        SET version = items.version + 1, status = 'PENDING', updated_at = now(),
            sent_at = CASE WHEN items.status = 'PENDING' THEN items.sent_at END
        """,
        (user_id, type, source_id),
    )


def delete(conn: psycopg.Connection, type: Type, source_id: UUID) -> None:
    conn.execute("DELETE FROM items WHERE type = %s AND source_id = %s", (type, source_id))


def mark_sent(conn: psycopg.Connection) -> list[dict]:
    """Every item that isn't on the queue yet, now marked as sent. Send them before the transaction ends."""
    return conn.execute(
        """
        UPDATE items SET sent_at = now()
        WHERE id IN (SELECT id FROM items WHERE status = 'PENDING' AND sent_at IS NULL FOR UPDATE SKIP LOCKED)
        RETURNING id, user_id, type
        """
    ).fetchall()


def find_pending(conn: psycopg.Connection, item_id: UUID) -> dict | None:
    return conn.execute(
        "SELECT id, user_id, type, source_id, version FROM items WHERE id = %s AND status = 'PENDING'", (item_id,)
    ).fetchone()


def list_saved(conn: psycopg.Connection, item_id: UUID) -> dict[str, UUID]:
    """The item's passages that have a vector from today's model, by the MD5 of their text."""
    rows = conn.execute(
        "SELECT id, md5(text) AS hash FROM passages WHERE item_id = %s AND vector_model = %s", (item_id, titan.MODEL)
    ).fetchall()
    return {row["hash"]: row["id"] for row in rows}


def replace_passages(
    conn: psycopg.Connection, item: dict, content: Content, kept: dict[UUID, Passage], new: list[tuple[Passage, str]]
) -> None:
    """`kept` has the saved passages whose text hasn't changed, and `new` has each other one with its vector."""
    if not conn.execute("SELECT 1 FROM items WHERE id = %s FOR UPDATE", (item["id"],)).fetchone():
        return  # it was deleted in the meantime
    conn.execute(
        "DELETE FROM passages WHERE item_id = %s AND id <> ALL(%s::uuid[])",
        (item["id"], f"{{{','.join(map(str, kept))}}}"),
    )
    updated = 0
    for batch in batched(kept.items(), AT_ONCE):
        updated += len(
            conn.execute(
                """
                UPDATE passages SET place = p.place, written_by = p.written_by, about_user = p.about_user,
                    item_date = p.item_date, details = p.details
                FROM jsonb_to_recordset(%s::jsonb)
                    AS p(id uuid, place text, written_by text, about_user boolean, item_date date, details jsonb)
                WHERE passages.id = p.id RETURNING passages.id
                """,
                (Jsonb([_fields(passage, content) | {"id": str(id)} for id, passage in batch]),),
            ).fetchall()
        )
    if updated != len(kept):
        raise RuntimeError("Another run replaced the passages in the meantime")
    for batch in batched(new, AT_ONCE):
        conn.execute(
            """
            INSERT INTO passages
                (item_id, user_id, place, text, vector, vector_model, written_by, about_user, item_date, details)
            SELECT %s, %s, p.place, p.text, p.vector::vector, %s, p.written_by, p.about_user, p.item_date, p.details
            FROM jsonb_to_recordset(%s::jsonb)
                AS p(place text, text text, vector text, written_by text, about_user boolean, item_date date,
                     details jsonb)
            """,
            (
                item["id"],
                item["user_id"],
                titan.MODEL,
                Jsonb(
                    [_fields(passage, content) | {"text": passage.text, "vector": vector} for passage, vector in batch]
                ),
            ),
        )
    conn.execute("UPDATE items SET name = %s WHERE id = %s", (content.name, item["id"]))


def finish(conn: psycopg.Connection, item: dict, status: Literal["DONE", "FAILED"]) -> None:
    """If the item changed during the run, it stays PENDING, ready to be sent again."""
    conn.execute(
        """
        UPDATE items SET updated_at = now(), status = CASE WHEN version = %s THEN %s ELSE 'PENDING' END,
            sent_at = CASE WHEN version = %s THEN sent_at END
        WHERE id = %s
        """,
        (item["version"], status, item["version"], item["id"]),
    )


def _fields(passage: Passage, content: Content) -> dict:
    return {
        "place": passage.place,
        "written_by": passage.written_by,
        "about_user": passage.about_user,
        "item_date": (passage.item_date or content.item_date).isoformat(),
        "details": passage.details,
    }

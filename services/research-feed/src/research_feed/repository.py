"""Reads and writes the research feed tables (and reads the investor-profile tables) in Postgres."""

import json
import os
import uuid
from datetime import datetime
from pathlib import Path

from jimmy_core.db import connection
from jimmy_core.gmail import MessageMeta
from psycopg.types.json import Jsonb

from .models import Extracted, Judgement

MIGRATIONS_DIR = Path(os.environ.get("MIGRATIONS_DIR", Path(__file__).resolve().parents[2] / "migrations"))


def apply_migrations() -> None:
    with connection() as conn:
        conn.execute("SELECT pg_advisory_lock(434343)")
        try:
            for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
                lines = [line for line in path.read_text().splitlines() if not line.strip().startswith("--")]
                for statement in "\n".join(lines).split(";"):
                    if statement.strip():
                        conn.execute(statement)
                conn.commit()
        finally:
            conn.execute("SELECT pg_advisory_unlock(434343)")


# --- syncs and connection ----------------------------------------------------------------------------


def get_sync(sync_id: str) -> dict | None:
    with connection() as conn:
        return conn.execute("SELECT * FROM mail_syncs WHERE id = %s", (sync_id,)).fetchone()


def set_sync_status(sync_id: str, status: str, error: str | None = None) -> None:
    with connection() as conn:
        conn.execute(
            """
            UPDATE mail_syncs SET status = %s, error = %s,
              started_at = COALESCE(started_at, CASE WHEN %s <> 'queued' THEN now() END),
              finished_at = CASE WHEN %s IN ('succeeded', 'failed') THEN now() ELSE finished_at END
            WHERE id = %s
            """,
            (status, error, status, status, sync_id),
        )


def add_counts(sync_id: str, *, listed: int = 0, research: int = 0, scored: int = 0) -> None:
    with connection() as conn:
        conn.execute(
            """
            UPDATE mail_syncs SET emails_listed = emails_listed + %s, research_found = research_found + %s,
              items_scored = items_scored + %s WHERE id = %s
            """,
            (listed, research, scored, sync_id),
        )


def get_connection(user_id: str) -> dict | None:
    with connection() as conn:
        return conn.execute("SELECT * FROM mail_connections WHERE user_id = %s", (user_id,)).fetchone()


def set_connection_status(user_id: str, status: str) -> None:
    with connection() as conn:
        conn.execute(
            "UPDATE mail_connections SET status = %s, updated_at = now() WHERE user_id = %s", (status, user_id)
        )


# --- emails ------------------------------------------------------------------------------------------


def insert_new_ids(user_id: str, sync_id: str, message_ids: list[str]) -> int:
    """Adds ids not seen before (screening = pending); returns how many were new."""
    with connection() as conn, conn.cursor() as cur:
        before = cur.execute("SELECT count(*) AS n FROM emails WHERE user_id = %s", (user_id,)).fetchone()["n"]
        cur.executemany(
            """
            INSERT INTO emails (user_id, gmail_message_id, sync_id, screening) VALUES (%s, %s, %s, 'pending')
            ON CONFLICT (user_id, gmail_message_id) DO NOTHING
            """,
            [(user_id, mid, sync_id) for mid in message_ids],
        )
        after = cur.execute("SELECT count(*) AS n FROM emails WHERE user_id = %s", (user_id,)).fetchone()["n"]
    return after - before


def pending_screening(user_id: str) -> list[str]:
    with connection() as conn:
        rows = conn.execute(
            "SELECT gmail_message_id FROM emails WHERE user_id = %s AND screening = 'pending'", (user_id,)
        ).fetchall()
    return [r["gmail_message_id"] for r in rows]


def save_screening(user_id: str, results: list[tuple[MessageMeta, bool, str]]) -> None:
    with connection() as conn, conn.cursor() as cur:
        cur.executemany(
            """
            UPDATE emails SET thread_id = %s, from_address = %s, subject = %s, received_at = %s,
              screening = %s, screening_reason = %s
            WHERE user_id = %s AND gmail_message_id = %s
            """,
            [
                (
                    m.thread_id,
                    m.from_address[:300],
                    m.subject[:500],
                    m.received_at,
                    "research" if is_research else "not_research",
                    reason[:300],
                    user_id,
                    m.id,
                )
                for m, is_research, reason in results
            ],  # fmt: skip
        )


def research_to_fetch(user_id: str) -> list[str]:
    with connection() as conn:
        rows = conn.execute(
            "SELECT gmail_message_id FROM emails WHERE user_id = %s AND screening = 'research' AND fetched_at IS NULL",
            (user_id,),
        ).fetchall()
    return [r["gmail_message_id"] for r in rows]


def mark_fetched(user_id: str, message_id: str) -> None:
    with connection() as conn:
        conn.execute(
            "UPDATE emails SET fetched_at = now() WHERE user_id = %s AND gmail_message_id = %s", (user_id, message_id)
        )


def research_to_extract(user_id: str) -> list[dict]:
    with connection() as conn:
        return conn.execute(
            """
            SELECT e.gmail_message_id, e.received_at, e.from_address, e.subject FROM emails e
            LEFT JOIN research_items r ON r.user_id = e.user_id AND r.gmail_message_id = e.gmail_message_id
            WHERE e.user_id = %s AND e.screening = 'research' AND e.fetched_at IS NOT NULL AND r.id IS NULL
            """,
            (user_id,),
        ).fetchall()


def save_research_item(
    user_id: str, message_id: str, received_at: datetime, s3_prefix: str, item: Extracted, version: str
) -> None:
    with connection() as conn:
        conn.execute(
            """
            INSERT INTO research_items (id, user_id, gmail_message_id, received_at, s3_prefix, title, source, authors,
              doc_type, summary, key_points, companies, industries, regions, themes, macro_topics, call,
              extractor_version)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (user_id, gmail_message_id) DO NOTHING
            """,
            (
                str(uuid.uuid4()), user_id, message_id, received_at, s3_prefix, item.title[:500], item.source,
                Jsonb(item.authors), item.doc_type, item.summary, Jsonb(item.key_points),
                Jsonb([c.model_dump() for c in item.companies]), Jsonb(item.industries), Jsonb(item.regions),
                Jsonb(item.themes), Jsonb(item.macro_topics), Jsonb(item.call.model_dump()), version,
            ),
        )  # fmt: skip


# --- scoring -----------------------------------------------------------------------------------------

ITEM_COLUMNS = (
    "r.id::text AS id, r.received_at, r.title, r.source, r.doc_type, r.summary, r.key_points, r.companies, "
    "r.industries, r.regions, r.themes, r.macro_topics, r.call"
)


def items_to_score(user_id: str) -> list[dict]:
    with connection() as conn:
        return conn.execute(
            f"""
            SELECT {ITEM_COLUMNS} FROM research_items r
            LEFT JOIN feed_items f ON f.user_id = r.user_id AND f.item_id = r.id
            WHERE r.user_id = %s AND f.item_id IS NULL
            """,
            (user_id,),
        ).fetchall()


def items_to_rejudge(user_id: str, judge_version: str, fingerprint: str, days: int = 30) -> list[dict]:
    with connection() as conn:
        return conn.execute(
            f"""
            SELECT {ITEM_COLUMNS} FROM research_items r
            JOIN feed_items f ON f.user_id = r.user_id AND f.item_id = r.id
            WHERE r.user_id = %s AND r.received_at > now() - make_interval(days => %s)
              AND (f.judge_version <> %s OR f.inputs_fingerprint <> %s)
            """,
            (user_id, days, judge_version, fingerprint),
        ).fetchall()


def has_feed(user_id: str) -> bool:
    with connection() as conn:
        return conn.execute("SELECT 1 FROM feed_items WHERE user_id = %s LIMIT 1", (user_id,)).fetchone() is not None


def next_batch_seq(user_id: str) -> int:
    with connection() as conn:
        row = conn.execute(
            "SELECT COALESCE(MAX(batch_seq), 0) + 1 AS next FROM feed_items WHERE user_id = %s", (user_id,)
        ).fetchone()
    return int(row["next"])


def insert_judgements(
    user_id: str, sync_id: str, placed: list[tuple[Judgement, int, int]], judge_version: str, fingerprint: str
) -> None:
    """New feed items with their permanent timeline position (batch_seq, batch_rank)."""
    with connection() as conn, conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO feed_items (user_id, item_id, score, reasons, matched, judge_version, inputs_fingerprint,
              batch_seq, batch_rank, sync_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (user_id, item_id) DO NOTHING
            """,
            [
                (
                    user_id,
                    j.item_id,
                    j.score,
                    Jsonb([r.model_dump() for r in j.reasons]),
                    Jsonb(j.matched.model_dump()),
                    judge_version,
                    fingerprint,
                    seq,
                    rank,
                    sync_id,
                )
                for j, seq, rank in placed
            ],  # fmt: skip
        )


def update_judgements(user_id: str, judgements: list[Judgement], judge_version: str, fingerprint: str) -> None:
    """Re-judged items: new score and reasons; the timeline position is never changed."""
    with connection() as conn, conn.cursor() as cur:
        cur.executemany(
            """
            UPDATE feed_items SET score = %s, reasons = %s, matched = %s, judge_version = %s, inputs_fingerprint = %s,
              scored_at = now()
            WHERE user_id = %s AND item_id = %s
            """,
            [
                (
                    j.score,
                    Jsonb([r.model_dump() for r in j.reasons]),
                    Jsonb(j.matched.model_dump()),
                    judge_version,
                    fingerprint,
                    user_id,
                    j.item_id,
                )
                for j in judgements
            ],  # fmt: skip
        )


# --- investor profile (read-only; tables owned by services/investor-profile) -------------------------


def latest_profile(user_id: str) -> dict | None:
    with connection() as conn:
        row = conn.execute(
            "SELECT version, data FROM profiles WHERE user_id = %s ORDER BY version DESC LIMIT 1", (user_id,)
        ).fetchone()
    if row and isinstance(row["data"], str):
        row["data"] = json.loads(row["data"])
    return row


def current_holdings(user_id: str) -> list[str]:
    with connection() as conn:
        rows = conn.execute(
            """
            SELECT symbol FROM lots WHERE user_id = %s AND close_day IS NULL
            GROUP BY symbol HAVING sum(CASE WHEN side = 'long' THEN quantity ELSE -quantity END) > 0.000001
            ORDER BY symbol
            """,
            (user_id,),
        ).fetchall()
    return [r["symbol"] for r in rows]


def recently_traded(user_id: str, days: int = 90) -> list[str]:
    with connection() as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT symbol FROM transactions
            WHERE user_id = %s AND symbol IS NOT NULL AND kind IN ('buy', 'sell', 'short', 'cover')
              AND day > (now() - make_interval(days => %s))::date
            ORDER BY symbol
            """,
            (user_id, days),
        ).fetchall()
    return [r["symbol"] for r in rows]

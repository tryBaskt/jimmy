"""The watchlist_check table: one row for each paper and idea. A PENDING row is work still to do."""

from typing import Literal
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from api.prompts.store import Versions
from api.research_papers.quotes import Quote

Direction = Literal["SUPPORTS", "CONTRADICTS", "MIXED"]


class Result(BaseModel):
    match_pct: int
    direction: Direction | None
    explanation: str
    evidence: list[Quote]
    llm_model: str
    prompt_versions: Versions


class Check(BaseModel):
    """What users see. The result is empty until the check is DONE."""

    id: UUID
    idea_name: str
    status: Literal["PENDING", "DONE", "FAILED"]
    match_pct: int | None
    direction: Direction | None
    explanation: str | None
    evidence: list[Quote] | None
    error: str | None


def lock_user(conn: psycopg.Connection, user_id: str) -> None:
    """Hold this while adding a paper, an idea, or a portfolio's profile, or removing an idea, so that two at the same
    moment can't miss each other.

    It's released when the transaction ends.
    """
    conn.execute("SELECT pg_advisory_xact_lock(hashtext('watchlist_check'), hashtext(%s))", (user_id,))


def add_for_paper(conn: psycopg.Connection, user_id: str, paper_id: UUID) -> None:
    conn.execute(
        """
        INSERT INTO watchlist_check (research_paper_id, watchlist_id)
        SELECT %s, id FROM research_watchlist WHERE user_id = %s AND status = 'ACTIVE'
        """,
        (paper_id, user_id),
    )


def add_for_idea(conn: psycopg.Connection, user_id: str, idea_id: UUID) -> None:
    conn.execute(
        """
        INSERT INTO watchlist_check (research_paper_id, watchlist_id)
        SELECT p.id, w.id
        FROM research_watchlist w JOIN research_papers p ON p.user_id = w.user_id
        WHERE w.id = %s AND w.user_id = %s
        """,
        (idea_id, user_id),
    )


def mark_idea_deleted(conn: psycopg.Connection, idea_id: UUID) -> None:
    conn.execute(
        "UPDATE watchlist_check SET status = 'WATCHLIST_DELETED', updated_at = now() WHERE watchlist_id = %s",
        (idea_id,),
    )


def list_for_paper(conn: psycopg.Connection, paper_id: UUID) -> list[Check]:
    rows = conn.execute(
        """
        SELECT c.id, w.name AS idea_name, c.status, c.match_pct, c.direction, c.explanation, c.evidence, c.error
        FROM watchlist_check c JOIN research_watchlist w ON w.id = c.watchlist_id
        WHERE c.research_paper_id = %s AND c.status <> 'WATCHLIST_DELETED'
        ORDER BY c.match_pct DESC NULLS LAST, w.name, c.id
        """,
        (paper_id,),
    ).fetchall()
    return [Check(**row) for row in rows]


def mark_sent(conn: psycopg.Connection) -> list[dict]:
    """Every check that isn't on the queue yet, now marked as sent. Send them before the transaction ends."""
    return conn.execute(
        """
        UPDATE watchlist_check c SET sent_at = now()
        FROM research_papers p
        WHERE p.id = c.research_paper_id
          AND c.id IN (
              SELECT id FROM watchlist_check WHERE status = 'PENDING' AND sent_at IS NULL FOR UPDATE SKIP LOCKED
          )
        RETURNING c.id, p.user_id
        """
    ).fetchall()


def claim(conn: psycopg.Connection, check_id: UUID) -> dict | None:
    """What's needed to run the check, or None if it isn't PENDING or another Lambda is running it.

    A Lambda can't run for longer than 15 minutes, so a claim older than that was cut off.
    """
    return conn.execute(
        """
        UPDATE watchlist_check c SET claimed_at = now()
        FROM research_papers p, research_watchlist w
        WHERE c.id = %s AND c.status = 'PENDING' AND p.id = c.research_paper_id AND w.id = c.watchlist_id
          AND (c.claimed_at IS NULL OR c.claimed_at < now() - interval '15 minutes')
        RETURNING p.user_id, p.s3_key, w.description, w.counts, w.does_not_count
        """,
        (check_id,),
    ).fetchone()


def release(conn: psycopg.Connection, check_id: UUID) -> None:
    """Let the next try claim it."""
    conn.execute("UPDATE watchlist_check SET claimed_at = NULL WHERE id = %s", (check_id,))


# Both leave the row alone if its idea was removed while the check was running


def save_result(conn: psycopg.Connection, check_id: UUID, result: Result) -> None:
    conn.execute(
        """
        UPDATE watchlist_check
        SET status = 'DONE', match_pct = %s, direction = %s, explanation = %s, evidence = %s,
            llm_model = %s, prompt_versions = %s, updated_at = now()
        WHERE id = %s AND status = 'PENDING'
        """,
        (
            result.match_pct,
            result.direction,
            result.explanation,
            Jsonb([quote.model_dump() for quote in result.evidence]),
            result.llm_model,
            Jsonb(result.prompt_versions),
            check_id,
        ),
    )


def save_failure(conn: psycopg.Connection, check_id: UUID, error: str) -> None:
    conn.execute(
        "UPDATE watchlist_check SET status = 'FAILED', error = %s, updated_at = now()"
        " WHERE id = %s AND status = 'PENDING'",
        (error, check_id),
    )

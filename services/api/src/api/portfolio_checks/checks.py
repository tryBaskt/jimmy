"""The portfolio_checks table: one row for each paper and portfolio. A PENDING row is work still to do."""

from typing import Literal
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from api.prompts.store import Versions
from api.research_papers.quotes import Quote

# A paper is highlighted for the portfolios it scores at least this much for
HIGHLIGHT_SCORE = 70


class Result(BaseModel):
    score: int
    traits: list[str]
    explanation: str
    evidence: list[Quote]
    profile_created_at: str
    llm_model: str
    prompt_versions: Versions


class Check(BaseModel):
    """What users see. The result is empty until the check is DONE."""

    id: UUID
    portfolio_name: str
    status: Literal["PENDING", "DONE", "FAILED"]
    score: int | None
    traits: list[str] | None
    explanation: str | None
    evidence: list[Quote] | None
    error: str | None


# Hold watchlist_checks.checks.lock_user while calling either of these, so that a paper and a profile added at the same
# moment can't miss each other


def add_for_paper(conn: psycopg.Connection, user_id: str, paper_id: UUID) -> None:
    """One check for each portfolio that has a profile."""
    conn.execute(
        """
        INSERT INTO portfolio_checks (research_paper_id, portfolio_id)
        SELECT %s, p.id FROM portfolios p
        WHERE p.user_id = %s
          AND EXISTS (SELECT 1 FROM portfolio_uploads u WHERE u.portfolio_id = p.id AND u.status = 'DONE')
        """,
        (paper_id, user_id),
    )


def add_for_new_profile(conn: psycopg.Connection, portfolio_id: UUID) -> None:
    """Check the last 30 days of papers against it. New rows replace the old ones, so a check that is still running
    against the last profile has nowhere to save its result."""
    conn.execute(
        """
        DELETE FROM portfolio_checks c USING research_papers r
        WHERE r.id = c.research_paper_id AND c.portfolio_id = %s AND r.created_at > now() - interval '30 days'
        """,
        (portfolio_id,),
    )
    conn.execute(
        """
        INSERT INTO portfolio_checks (research_paper_id, portfolio_id)
        SELECT r.id, p.id FROM portfolios p JOIN research_papers r ON r.user_id = p.user_id
        WHERE p.id = %s AND r.created_at > now() - interval '30 days'
        """,
        (portfolio_id,),
    )


def list_for_paper(conn: psycopg.Connection, paper_id: UUID) -> list[Check]:
    rows = conn.execute(
        """
        SELECT c.id, p.name AS portfolio_name, c.status, c.score, c.traits, c.explanation, c.evidence, c.error
        FROM portfolio_checks c JOIN portfolios p ON p.id = c.portfolio_id
        WHERE c.research_paper_id = %s
        ORDER BY c.score DESC NULLS LAST, p.name
        """,
        (paper_id,),
    ).fetchall()
    return [Check(**row) for row in rows]


def mark_sent(conn: psycopg.Connection) -> list[dict]:
    """Every check that isn't on the queue yet, now marked as sent. Send them before the transaction ends."""
    return conn.execute(
        """
        UPDATE portfolio_checks c SET sent_at = now()
        FROM research_papers r
        WHERE r.id = c.research_paper_id
          AND c.id IN (
              SELECT id FROM portfolio_checks WHERE status = 'PENDING' AND sent_at IS NULL FOR UPDATE SKIP LOCKED
          )
        RETURNING c.id, r.user_id
        """
    ).fetchall()


def claim(conn: psycopg.Connection, check_id: UUID) -> dict | None:
    """What's needed to run the check, or None if it isn't PENDING or another Lambda is running it.

    A Lambda can't run for longer than 15 minutes, so a claim older than that was cut off.
    """
    return conn.execute(
        """
        UPDATE portfolio_checks c SET claimed_at = now()
        FROM research_papers r
        WHERE c.id = %s AND c.status = 'PENDING' AND r.id = c.research_paper_id
          AND (c.claimed_at IS NULL OR c.claimed_at < now() - interval '15 minutes')
        RETURNING c.portfolio_id, r.user_id, r.s3_key
        """,
        (check_id,),
    ).fetchone()


def release(conn: psycopg.Connection, check_id: UUID) -> None:
    """Let the next try claim it."""
    conn.execute("UPDATE portfolio_checks SET claimed_at = NULL WHERE id = %s", (check_id,))


def save_result(conn: psycopg.Connection, check_id: UUID, result: Result) -> None:
    conn.execute(
        """
        UPDATE portfolio_checks
        SET status = 'DONE', score = %s, traits = %s, explanation = %s, evidence = %s,
            profile_created_at = %s::timestamptz, llm_model = %s, prompt_versions = %s, updated_at = now()
        WHERE id = %s AND status = 'PENDING'
        """,
        (
            result.score,
            Jsonb(result.traits),
            result.explanation,
            Jsonb([quote.model_dump() for quote in result.evidence]),
            result.profile_created_at,
            result.llm_model,
            Jsonb(result.prompt_versions),
            check_id,
        ),
    )


def save_failure(conn: psycopg.Connection, check_id: UUID, error: str) -> None:
    conn.execute(
        "UPDATE portfolio_checks SET status = 'FAILED', error = %s, updated_at = now()"
        " WHERE id = %s AND status = 'PENDING'",
        (error, check_id),
    )

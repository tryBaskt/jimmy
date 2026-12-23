"""The portfolio_uploads and portfolio_reports tables: the statements a user uploads together, and each statement.

A PENDING report still has to be read. A PENDING upload still needs its profile, which waits until all of its reports have
been read. Reports are read side by side, but a portfolio's profiles are written one at a time, because each builds on
the one before.
"""

from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from api.prompts.store import Versions


def create_upload(conn: psycopg.Connection, portfolio_id: UUID) -> UUID:
    return conn.execute(
        "INSERT INTO portfolio_uploads (portfolio_id) VALUES (%s) RETURNING id", (portfolio_id,)
    ).fetchone()["id"]


def add(
    conn: psycopg.Connection,
    portfolio_id: UUID,
    upload_id: UUID,
    file_name: str,
    s3_key: str,
    file_hash: str,
    month: str | None,
) -> bool:
    """False if the portfolio already has this file. One that failed, or whose upload did, is tried again."""
    return bool(
        conn.execute(
            """
            INSERT INTO portfolio_reports (portfolio_id, upload_id, file_name, s3_key, file_hash, report_month)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (portfolio_id, file_hash) DO UPDATE
            SET status = 'PENDING', problem = NULL, sent_at = NULL, claimed_at = NULL,
                upload_id = excluded.upload_id, file_name = excluded.file_name, updated_at = now()
            WHERE portfolio_reports.status = 'FAILED'
               OR EXISTS (
                   SELECT 1 FROM portfolio_uploads u WHERE u.id = portfolio_reports.upload_id AND u.status = 'FAILED'
               )
            RETURNING id
            """,
            (portfolio_id, upload_id, file_name, s3_key, file_hash, month),
        ).fetchone()
    )


def list_for_portfolio(conn: psycopg.Connection, portfolio_id: UUID) -> list[dict]:
    return conn.execute(
        """
        SELECT r.id, r.file_name, r.s3_key, r.report_month, r.status, r.problem,
               u.id AS upload_id, u.status AS upload_status, u.problem AS upload_problem
        FROM portfolio_reports r JOIN portfolio_uploads u ON u.id = r.upload_id
        WHERE r.portfolio_id = %s ORDER BY r.report_month DESC NULLS FIRST, r.created_at DESC
        """,
        (portfolio_id,),
    ).fetchall()


def mark_sent(conn: psycopg.Connection) -> list[tuple[dict, str]]:
    """The messages that aren't on the queue yet, each with its user's ID. Send them before the transaction ends."""
    to_read = conn.execute(
        """
        UPDATE portfolio_reports r SET sent_at = now() FROM portfolios p
        WHERE p.id = r.portfolio_id AND r.status = 'PENDING' AND r.sent_at IS NULL
        RETURNING r.id, p.user_id
        """
    ).fetchall()
    to_write = conn.execute(
        """
        UPDATE portfolio_uploads u SET sent_at = now() FROM portfolios p
        WHERE p.id = u.portfolio_id AND u.status = 'PENDING' AND u.sent_at IS NULL
          AND NOT EXISTS (SELECT 1 FROM portfolio_reports r WHERE r.upload_id = u.id AND r.status = 'PENDING')
        RETURNING p.id, p.user_id
        """
    ).fetchall()
    return [({"report_id": str(r["id"])}, r["user_id"]) for r in to_read] + [
        ({"portfolio_id": str(p["id"])}, p["user_id"]) for p in to_write
    ]


# A Lambda can't run for longer than 15 minutes, so a claim older than that was cut off


def claim_report(conn: psycopg.Connection, report_id: UUID) -> dict | None:
    """None if it has already been read, or another Lambda is reading it."""
    return conn.execute(
        """
        UPDATE portfolio_reports r SET claimed_at = now() FROM portfolios p
        WHERE p.id = r.portfolio_id AND r.id = %s AND r.status = 'PENDING'
          AND (r.claimed_at IS NULL OR r.claimed_at < now() - interval '15 minutes')
        RETURNING r.id, r.s3_key, p.user_id
        """,
        (report_id,),
    ).fetchone()


def release_report(conn: psycopg.Connection, report_id: UUID) -> None:
    """Let the next try claim it."""
    conn.execute("UPDATE portfolio_reports SET claimed_at = NULL WHERE id = %s", (report_id,))


def finish_report(
    conn: psycopg.Connection,
    report_id: UUID,
    status: str,
    month: str | None,
    problem: str | None,
    prompt_versions: Versions,
) -> None:
    conn.execute(
        """
        UPDATE portfolio_reports
        SET status = %s, report_month = coalesce(%s, report_month), problem = %s, prompt_versions = %s,
            updated_at = now()
        WHERE id = %s AND status = 'PENDING'
        """,
        (status, month, problem, Jsonb(prompt_versions), report_id),
    )


def claim_upload(conn: psycopg.Connection, portfolio_id: UUID) -> dict | None:
    """The portfolio's oldest upload that is ready for its profile. None if there isn't one, or a Lambda is already
    writing one for this portfolio."""
    _lock(conn, portfolio_id)
    return conn.execute(
        """
        UPDATE portfolio_uploads u SET claimed_at = now() FROM portfolios p
        WHERE p.id = u.portfolio_id
          AND u.id = (
              SELECT id FROM portfolio_uploads ready WHERE portfolio_id = %s AND status = 'PENDING'
                AND NOT EXISTS (SELECT 1 FROM portfolio_reports r WHERE r.upload_id = ready.id AND r.status = 'PENDING')
              ORDER BY created_at LIMIT 1
          )
          AND NOT EXISTS (
              SELECT 1 FROM portfolio_uploads
              WHERE portfolio_id = p.id AND status = 'PENDING' AND claimed_at > now() - interval '15 minutes'
          )
        RETURNING u.id, p.user_id
        """,
        (portfolio_id,),
    ).fetchone()


def find_cut_off_upload(conn: psycopg.Connection, portfolio_id: UUID) -> dict | None:
    """The upload whose profile was being written when a Lambda was cut off."""
    return conn.execute(
        """
        SELECT u.id, p.user_id FROM portfolio_uploads u JOIN portfolios p ON p.id = u.portfolio_id
        WHERE p.id = %s AND u.status = 'PENDING' AND u.claimed_at < now() - interval '15 minutes'
        """,
        (portfolio_id,),
    ).fetchone()


def list_read(conn: psycopg.Connection, upload_id: UUID) -> list[UUID]:
    """The upload's reports that could be read."""
    rows = conn.execute(
        "SELECT id FROM portfolio_reports WHERE upload_id = %s AND status = 'DONE' ORDER BY created_at, id",
        (upload_id,),
    ).fetchall()
    return [row["id"] for row in rows]


def release_upload(conn: psycopg.Connection, upload_id: UUID) -> None:
    conn.execute("UPDATE portfolio_uploads SET claimed_at = NULL WHERE id = %s", (upload_id,))


def finish_upload(conn: psycopg.Connection, portfolio_id: UUID, upload_id: UUID, problem: str | None) -> None:
    """Save how it went, and mark the portfolio's other uploads as not sent, so that the next one gets its turn."""
    _lock(conn, portfolio_id)
    conn.execute(
        "UPDATE portfolio_uploads SET status = %s, problem = %s, updated_at = now() WHERE id = %s AND status = 'PENDING'",
        ("FAILED" if problem else "DONE", problem, upload_id),
    )
    conn.execute(
        "UPDATE portfolio_uploads SET sent_at = NULL WHERE portfolio_id = %s AND status = 'PENDING'", (portfolio_id,)
    )


def _lock(conn: psycopg.Connection, portfolio_id: UUID) -> None:
    """So that an upload that has just become ready can't be missed while another one finishes. Released with the
    transaction."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext('portfolio_uploads'), hashtext(%s))", (str(portfolio_id),))

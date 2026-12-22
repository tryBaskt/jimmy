"""The portfolio_reports table: one row for each statement. A PENDING row is work still to do.

Each portfolio's reports are read one at a time, oldest month first, because each profile builds on the one before.
"""

from uuid import UUID

import psycopg


def add(
    conn: psycopg.Connection, portfolio_id: UUID, file_name: str, s3_key: str, file_hash: str, month: str | None
) -> bool:
    """False if the portfolio already has this file. One that failed is tried again."""
    return bool(
        conn.execute(
            """
            INSERT INTO portfolio_reports (portfolio_id, file_name, s3_key, file_hash, report_month)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (portfolio_id, file_hash) DO UPDATE
            SET status = 'PENDING', problem = NULL, sent_at = NULL, claimed_at = NULL,
                file_name = excluded.file_name, updated_at = now()
            WHERE portfolio_reports.status = 'FAILED'
            RETURNING id
            """,
            (portfolio_id, file_name, s3_key, file_hash, month),
        ).fetchone()
    )


def list_for_portfolio(conn: psycopg.Connection, portfolio_id: UUID) -> list[dict]:
    return conn.execute(
        """
        SELECT id, file_name, s3_key, report_month, status, problem FROM portfolio_reports
        WHERE portfolio_id = %s ORDER BY report_month DESC NULLS FIRST, created_at DESC
        """,
        (portfolio_id,),
    ).fetchall()


def mark_sent(conn: psycopg.Connection) -> list[dict]:
    """The portfolios with reports that aren't on the queue yet. Send them before the transaction ends."""
    return conn.execute(
        """
        WITH sent AS (
            UPDATE portfolio_reports SET sent_at = now() WHERE status = 'PENDING' AND sent_at IS NULL
            RETURNING portfolio_id
        )
        SELECT id, user_id FROM portfolios WHERE id IN (SELECT portfolio_id FROM sent)
        """
    ).fetchall()


def claim_next(conn: psycopg.Connection, portfolio_id: UUID) -> dict | None:
    """The portfolio's oldest report still to read, or None if there isn't one, or another Lambda is reading one.

    A Lambda can't run for longer than 15 minutes, so a claim older than that was cut off.
    """
    _lock(conn, portfolio_id)
    return conn.execute(
        """
        UPDATE portfolio_reports r SET claimed_at = now()
        FROM portfolios p
        WHERE p.id = r.portfolio_id
          AND r.id = (
              SELECT id FROM portfolio_reports WHERE portfolio_id = %s AND status = 'PENDING'
              ORDER BY report_month NULLS LAST, created_at LIMIT 1
          )
          AND NOT EXISTS (
              SELECT 1 FROM portfolio_reports
              WHERE portfolio_id = p.id AND status = 'PENDING' AND claimed_at > now() - interval '15 minutes'
          )
        RETURNING r.id, r.s3_key, p.user_id
        """,
        (portfolio_id,),
    ).fetchone()


def release(conn: psycopg.Connection, report_id: UUID) -> None:
    """Let the next try claim it."""
    conn.execute("UPDATE portfolio_reports SET claimed_at = NULL WHERE id = %s", (report_id,))


def finish(
    conn: psycopg.Connection, portfolio_id: UUID, report_id: UUID, status: str, month: str | None, problem: str | None
) -> None:
    """Save how it went, and mark the portfolio's other reports as not sent, so that the next one gets its turn."""
    _lock(conn, portfolio_id)
    conn.execute(
        """
        UPDATE portfolio_reports
        SET status = %s, report_month = coalesce(%s, report_month), problem = %s, updated_at = now()
        WHERE id = %s AND status = 'PENDING'
        """,
        (status, month, problem, report_id),
    )
    conn.execute(
        "UPDATE portfolio_reports SET sent_at = NULL WHERE portfolio_id = %s AND status = 'PENDING'", (portfolio_id,)
    )


def find_cut_off(conn: psycopg.Connection, portfolio_id: UUID) -> UUID | None:
    """The report that was being read when a Lambda was cut off."""
    report = conn.execute(
        """
        SELECT id FROM portfolio_reports
        WHERE portfolio_id = %s AND status = 'PENDING' AND claimed_at < now() - interval '15 minutes'
        """,
        (portfolio_id,),
    ).fetchone()
    return report and report["id"]


def _lock(conn: psycopg.Connection, portfolio_id: UUID) -> None:
    """So that a report that's just been added can't be missed while another one finishes. Released with the
    transaction."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext('portfolio_reports'), hashtext(%s))", (str(portfolio_id),))

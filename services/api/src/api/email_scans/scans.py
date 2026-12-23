"""The email_scans and email_papers tables."""

from typing import Literal
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from api.prompts.store import Versions

PaperStatus = Literal["SAVED", "DUPLICATE", "NOT_RESEARCH", "SKIPPED", "FAILED"]


def get_account(conn: psycopg.Connection, account_id: UUID) -> dict | None:
    """None if the account isn't being scanned: it was removed, needs signing in to, or its user has no LLM key."""
    return conn.execute(
        """
        SELECT id, user_id, provider, encrypted_credentials
        FROM email_accounts WHERE id = %s AND status = 'ACTIVE' AND scan_since IS NOT NULL
        """,
        (account_id,),
    ).fetchone()


def mark_needs_sign_in(conn: psycopg.Connection, account_id: UUID) -> None:
    conn.execute(
        "UPDATE email_accounts SET status = 'NEEDS_SIGN_IN', updated_at = now() WHERE id = %s AND status = 'ACTIVE'",
        (account_id,),
    )


def save_credentials(conn: psycopg.Connection, account: dict, encrypted: bytes) -> None:
    """Replace the ones the scan started with, unless the user removed the account or signed in again meanwhile."""
    conn.execute(
        "UPDATE email_accounts SET encrypted_credentials = %s, updated_at = now()"
        " WHERE id = %s AND encrypted_credentials = %s",
        (encrypted, account["id"], account["encrypted_credentials"]),
    )


def start(conn: psycopg.Connection, account_id: UUID) -> bool:
    """Add a scan of the time since the last finished one. False if one is unfinished."""
    # The emails an unfinished scan saved are only kept for a day
    conn.execute(
        """
        UPDATE email_scans SET status = 'FAILED', error = 'It never finished.', finished_at = now()
        WHERE email_account_id = %s AND status = 'RUNNING' AND started_at < now() - interval '20 hours'
        """,
        (account_id,),
    )
    # It goes back 2 minutes more, because the last scan may have missed emails that had only just arrived. Papers it
    # already found aren't added again.
    started = conn.execute(
        """
        INSERT INTO email_scans (email_account_id, scanned_from, scanned_to)
        SELECT id, scanned_from, scanned_to FROM (
            SELECT a.id, now() AS scanned_to, greatest(a.scan_since, (
                SELECT max(s.scanned_to) - interval '2 minutes' FROM email_scans s WHERE s.email_account_id = a.id AND s.status = 'DONE'
            )) AS scanned_from
            FROM email_accounts a WHERE a.id = %s
        ) next WHERE scanned_from < scanned_to
        ON CONFLICT (email_account_id) WHERE status = 'RUNNING' DO NOTHING
        RETURNING id
        """,
        (account_id,),
    ).fetchone()
    return started is not None


def claim(conn: psycopg.Connection, account_id: UUID) -> dict | None:
    """The account's unfinished scan, or a new one.

    None if another Lambda is on it. A Lambda can't run for longer than 15 minutes, so
    a claim older than that was cut off.
    """
    start(conn, account_id)
    return conn.execute(
        """
        UPDATE email_scans SET claimed_at = now()
        WHERE email_account_id = %s AND status = 'RUNNING'
          AND (claimed_at IS NULL OR claimed_at < now() - interval '15 minutes')
        RETURNING id, scanned_from, scanned_to, fetched_at, emails_found
        """,
        (account_id,),
    ).fetchone()


def release(conn: psycopg.Connection, scan_id: UUID) -> None:
    """Let the next try claim it."""
    conn.execute("UPDATE email_scans SET claimed_at = NULL WHERE id = %s", (scan_id,))


def save_fetched(conn: psycopg.Connection, scan_id: UUID, emails_found: int) -> None:
    conn.execute("UPDATE email_scans SET fetched_at = now(), emails_found = %s WHERE id = %s", (emails_found, scan_id))


def finish(conn: psycopg.Connection, scan_id: UUID, error: str | None = None) -> None:
    """A DONE scan can have an error too, if it skipped some emails."""
    conn.execute(
        "UPDATE email_scans SET status = 'DONE', error = %s, finished_at = now() WHERE id = %s", (error, scan_id)
    )


def fail(conn: psycopg.Connection, account_id: UUID, error: str) -> None:
    """The next scan covers the same time again."""
    conn.execute(
        "UPDATE email_scans SET status = 'FAILED', error = %s, finished_at = now()"
        " WHERE email_account_id = %s AND status = 'RUNNING'",
        (error, account_id),
    )


def list_papers(conn: psycopg.Connection, account_id: UUID, message_id: str) -> list[dict]:
    """What was found in one email, on this scan or an earlier one."""
    return conn.execute(
        "SELECT id, url, file_name, status, retry_until < now() AS is_last_try"
        " FROM email_papers WHERE email_account_id = %s AND message_id = %s ORDER BY created_at, id",
        (account_id, message_id),
    ).fetchall()


def add_papers(
    conn: psycopg.Connection,
    account_id: UUID,
    scan_id: UUID,
    message_id: str,
    papers: list[tuple[str | None, str]],
    link_versions: Versions,
) -> None:
    """Each paper is its link, or None if it's attached, and its file name. `link_versions` is for the prompt that found
    the links."""
    for url, file_name in papers:
        conn.execute(
            "INSERT INTO email_papers (email_account_id, email_scan_id, message_id, url, file_name, prompt_versions)"
            " VALUES (%s, %s, %s, %s, %s, %s)",
            (account_id, scan_id, message_id, url, file_name, Jsonb(link_versions if url else {})),
        )


def finish_paper(
    conn: psycopg.Connection,
    email_paper_id: UUID,
    status: PaperStatus,
    reason: str | None = None,
    research_paper_id: UUID | None = None,
    *,
    prompt_versions: Versions,
) -> None:
    """`prompt_versions` is added to the one for the prompt that found the link."""
    conn.execute(
        """
        UPDATE email_papers
        SET status = %s, reason = %s, research_paper_id = %s,
            prompt_versions = coalesce(prompt_versions, '{}'::jsonb) || %s, updated_at = now()
        WHERE id = %s
        """,
        (status, reason, research_paper_id, Jsonb(prompt_versions), email_paper_id),
    )


def try_later(conn: psycopg.Connection, email_paper_id: UUID, reason: str) -> None:
    conn.execute("UPDATE email_papers SET reason = %s, updated_at = now() WHERE id = %s", (reason, email_paper_id))


# Links to a site that was down, last tried by a scan or yesterday's retry
WAITING = "status = 'PENDING' AND url IS NOT NULL AND updated_at < now() - interval '12 hours'"


def accounts_with_waiting_links(conn: psycopg.Connection) -> list[dict]:
    return conn.execute(
        f"""
        SELECT id, user_id FROM email_accounts
        WHERE status <> 'INACTIVE' AND id IN (SELECT email_account_id FROM email_papers WHERE {WAITING})
        """
    ).fetchall()


def list_waiting_links(conn: psycopg.Connection, account_id: UUID) -> list[dict]:
    return conn.execute(
        "SELECT id, url, file_name, status, retry_until < now() AS is_last_try"
        f" FROM email_papers WHERE email_account_id = %s AND {WAITING} ORDER BY created_at",
        (account_id,),
    ).fetchall()

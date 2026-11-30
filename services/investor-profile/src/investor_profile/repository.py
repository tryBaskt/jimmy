"""Reads and writes the service's tables in Postgres (Aurora)."""

import os
import uuid
from datetime import date
from pathlib import Path
from typing import Any

from jimmy_core.db import connection
from psycopg.types.json import Jsonb

from .models import Lot, Transaction

MIGRATIONS_DIR = Path(os.environ.get("MIGRATIONS_DIR", Path(__file__).resolve().parents[2] / "migrations"))


def apply_migrations() -> None:
    """Applies every migration file in order. Each statement is idempotent (see migrations/001_init.sql)."""
    with connection() as conn:
        conn.execute("SELECT pg_advisory_lock(424242)")
        try:
            for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
                for statement in _statements(path.read_text()):
                    conn.execute(statement)
                conn.commit()
        finally:
            conn.execute("SELECT pg_advisory_unlock(424242)")


def _statements(sql: str) -> list[str]:
    lines = [line for line in sql.splitlines() if not line.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


# --- runs and progress -------------------------------------------------------------------------------


def get_run(run_id: str) -> dict | None:
    with connection() as conn:
        return conn.execute("SELECT * FROM runs WHERE id = %s", (run_id,)).fetchone()


def set_status(run_id: str, status: str, error: str | None = None) -> None:
    with connection() as conn:
        conn.execute(
            """
            UPDATE runs SET status = %s, error = %s,
              started_at = COALESCE(started_at, CASE WHEN %s NOT IN ('queued') THEN now() END),
              finished_at = CASE WHEN %s IN ('succeeded', 'failed') THEN now() ELSE finished_at END
            WHERE id = %s
            """,
            (status, error, status, status, run_id),
        )


def add_event(run_id: str, status: str, message: str) -> None:
    with connection() as conn:
        conn.execute(
            "INSERT INTO run_events (run_id, status, message) VALUES (%s, %s, %s)", (run_id, status, message[:500])
        )


# --- documents and transactions ----------------------------------------------------------------------


def run_documents(run_id: str) -> list[dict]:
    with connection() as conn:
        return conn.execute("SELECT * FROM documents WHERE run_id = %s ORDER BY uploaded_at", (run_id,)).fetchall()


def update_document(
    document_id: str, *, parser: str, sha256: str, period_start: date | None, period_end: date | None
) -> None:
    with connection() as conn:
        conn.execute(
            "UPDATE documents SET parser = %s, sha256 = %s, period_start = %s, period_end = %s WHERE id = %s",
            (parser, sha256, period_start, period_end, document_id),
        )


def user_transactions(user_id: str) -> list[Transaction]:
    with connection() as conn:
        rows = conn.execute("SELECT * FROM transactions WHERE user_id = %s ORDER BY day, id", (user_id,)).fetchall()
    return [
        Transaction(
            id=r["id"],
            document_id=str(r["document_id"]),
            day=r["day"],
            settle_day=r["settle_day"],
            symbol=r["symbol"],
            description=r["description"] or "",
            code=r["code"],
            kind=r["kind"],
            quantity=float(r["quantity"]) if r["quantity"] is not None else None,
            price=float(r["price"]) if r["price"] is not None else None,
            amount=float(r["amount"]),
        )
        for r in rows
    ]


def insert_transactions(user_id: str, transactions: list[Transaction]) -> None:
    with connection() as conn, conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO transactions
              (id, user_id, document_id, day, settle_day, symbol, description, code, kind, quantity, price, amount)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO NOTHING
            """,
            [
                (
                    t.id,
                    user_id,
                    t.document_id,
                    t.day,
                    t.settle_day,
                    t.symbol,
                    t.description,
                    t.code,
                    t.kind,
                    t.quantity,
                    t.price,
                    t.amount,
                )
                for t in transactions
            ],  # fmt: skip
        )


def update_kinds(transactions: list[Transaction]) -> None:
    with connection() as conn, conn.cursor() as cur:
        cur.executemany("UPDATE transactions SET kind = %s WHERE id = %s", [(t.kind, t.id) for t in transactions])


def replace_lots(user_id: str, lots: list[Lot]) -> None:
    """Lots are rebuilt from the full history on every run, so a later upload can fill gaps."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM lots WHERE user_id = %s", (user_id,))
        cur.executemany(
            """
            INSERT INTO lots (user_id, symbol, side, quantity, open_day, open_price, open_txn_id,
                              close_day, close_price, close_txn_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (
                    user_id,
                    lot.symbol,
                    lot.side,
                    lot.quantity,
                    lot.open_day,
                    lot.open_price,
                    lot.open_txn_id,
                    lot.close_day,
                    lot.close_price,
                    lot.close_txn_id,
                )
                for lot in lots
            ],  # fmt: skip
        )


def user_lots(user_id: str) -> list[Lot]:
    with connection() as conn:
        rows = conn.execute("SELECT * FROM lots WHERE user_id = %s ORDER BY id", (user_id,)).fetchall()
    return [
        Lot(
            symbol=r["symbol"],
            side=r["side"],
            quantity=float(r["quantity"]),
            open_day=r["open_day"],
            open_price=float(r["open_price"]) if r["open_price"] is not None else None,
            open_txn_id=r["open_txn_id"],
            close_day=r["close_day"],
            close_price=float(r["close_price"]) if r["close_price"] is not None else None,
            close_txn_id=r["close_txn_id"],
        )
        for r in rows
    ]


# --- enrichments -------------------------------------------------------------------------------------


def user_enrichments(user_id: str) -> dict[tuple[str, str, str], dict]:
    with connection() as conn:
        rows = conn.execute("SELECT * FROM enrichments WHERE user_id = %s", (user_id,)).fetchall()
    return {(r["enricher"], r["subject_type"], r["subject_id"]): r for r in rows}


def save_enrichment(
    user_id: str,
    run_id: str,
    *,
    enricher: str,
    version: str,
    subject_type: str,
    subject_id: str,
    fingerprint: str,
    data: dict[str, Any],
    summary: str | None,
) -> None:
    with connection() as conn:
        conn.execute(
            """
            INSERT INTO enrichments (user_id, enricher, version, subject_type, subject_id, fingerprint, run_id,
                                     data, summary, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, now())
            ON CONFLICT (user_id, enricher, subject_type, subject_id) DO UPDATE SET
              version = EXCLUDED.version, fingerprint = EXCLUDED.fingerprint, run_id = EXCLUDED.run_id,
              data = EXCLUDED.data, summary = EXCLUDED.summary, created_at = now()
            """,
            (user_id, enricher, version, subject_type, subject_id, fingerprint, run_id, Jsonb(data), summary),
        )


# --- profiles ----------------------------------------------------------------------------------------


def save_profile(user_id: str, run_id: str, data: dict, evidence: list[dict]) -> int:
    with connection() as conn:
        row = conn.execute(
            "SELECT COALESCE(MAX(version), 0) + 1 AS next FROM profiles WHERE user_id = %s", (user_id,)
        ).fetchone()
        version = row["next"]
        conn.execute(
            "INSERT INTO profiles (id, user_id, run_id, version, data, evidence) VALUES (%s, %s, %s, %s, %s, %s)",
            (str(uuid.uuid4()), user_id, run_id, version, Jsonb(data), Jsonb(evidence)),
        )
    return version

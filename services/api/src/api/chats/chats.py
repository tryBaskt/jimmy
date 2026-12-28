"""The chats, and the questions in them. A question is an exchange: its record is in Postgres, and what was asked and
answered is in S3."""

import textwrap
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from api import exchanges
from api.prompts.store import Versions
from jimmy_common import db

NAME_LENGTH = 60


class Source(BaseModel):
    """Where something in an answer came from."""

    type: str | None = None  # such as RESEARCH_PAPER, or None if it isn't one of the user's items
    item_id: UUID | None = None
    name: str
    place: str | None = None  # where in the item, such as page 6
    url: str | None = None
    quote: str | None = None


class Question(BaseModel):
    id: UUID
    question: str
    status: Literal["PENDING", "DONE", "FAILED"]
    steps: list[str] = []  # what Jimmy did before he answered, a short line for each
    seconds: int | None = None  # how long that took
    answer: str | None  # in Markdown
    sources: list[Source]
    problem: str | None  # why there's no answer
    created_at: datetime


class Chat(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    updated_at: datetime


def list_for_user(user_id: str) -> list[Chat]:
    """Last used first, without the ones for questions in notes."""
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT id, name, created_at, updated_at FROM chats
            WHERE user_id = %s AND deleted_at IS NULL AND note_id IS NULL ORDER BY updated_at DESC
            """,
            (user_id,),
        ).fetchall()
    return [Chat(**row) for row in rows]


def find(user_id: str, chat_id: UUID) -> Chat | None:
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT id, name, created_at, updated_at FROM chats
            WHERE id = %s AND user_id = %s AND deleted_at IS NULL
            """,
            (chat_id, user_id),
        ).fetchone()
    return Chat(**row) if row else None


def create(conn: psycopg.Connection, user_id: str, question: str) -> UUID:
    name = textwrap.shorten(question, NAME_LENGTH, placeholder="…") or question[:NAME_LENGTH]
    return conn.execute("INSERT INTO chats (user_id, name) VALUES (%s, %s) RETURNING id", (user_id, name)).fetchone()[
        "id"
    ]


def find_or_create_for_note(conn: psycopg.Connection, user_id: str, note_id: UUID, name: str) -> UUID:
    """The chat with the questions asked in a note. It has the note's name."""
    return conn.execute(
        """
        INSERT INTO chats (user_id, name, note_id) VALUES (%s, %s, %s)
        ON CONFLICT (note_id) WHERE deleted_at IS NULL DO UPDATE SET name = excluded.name RETURNING id
        """,
        (user_id, name, note_id),
    ).fetchone()["id"]


def add_question(
    conn: psycopg.Connection, user_id: str, chat_id: UUID, question: str, llm_model: str, note: dict | None = None
) -> UUID:
    """`note` is what the question was asked in, if it's from one. Call `requests.send_waiting` afterwards."""
    id = uuid4()
    s3_key = exchanges.key_for(user_id, id)
    exchanges.write(s3_key, {"question": question, "answer": None, "note": note})
    conn.execute(
        """
        INSERT INTO exchanges (id, user_id, feature, status, s3_key, llm_model, prompt_versions, chat_id)
        VALUES (%s, %s, 'JIMMY', 'PENDING', %s, %s, '{}', %s)
        """,
        (id, user_id, s3_key, llm_model, chat_id),
    )
    conn.execute("UPDATE chats SET updated_at = now() WHERE id = %s", (chat_id,))
    return id


def list_questions(chat_id: UUID, answered_only: bool = False, newest: int | None = None) -> list[Question]:
    """Oldest first. `newest` limits it to that many of the latest ones."""
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT id, status, problem, s3_key, created_at FROM exchanges
            WHERE chat_id = %s AND (status = 'DONE' OR NOT %s) ORDER BY created_at DESC, id LIMIT %s
            """,
            (chat_id, answered_only, newest),
        ).fetchall()
    with ThreadPoolExecutor() as pool:
        saved = list(pool.map(lambda row: exchanges.read(row["s3_key"]), rows))
    return [
        Question(
            **row,
            question=content["question"],
            steps=content.get("steps", []),
            seconds=content.get("seconds"),
            answer=content["answer"],
            sources=content.get("sources", []),
        )
        for row, content in reversed(list(zip(rows, saved)))
    ]


def find_pending(exchange_id: UUID) -> dict | None:
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT e.id, e.user_id, e.chat_id, e.s3_key, e.llm_model, c.note_id, c.deleted_at IS NOT NULL AS deleted
            FROM exchanges e JOIN chats c ON c.id = e.chat_id WHERE e.id = %s AND e.status = 'PENDING'
            """,
            (exchange_id,),
        ).fetchone()


def finish(
    conn: psycopg.Connection, exchange_id: UUID, llm_model: str, prompt_versions: Versions, problem: str | None
) -> None:
    conn.execute(
        "UPDATE exchanges SET status = %s, problem = %s, llm_model = %s, prompt_versions = %s WHERE id = %s",
        ("FAILED" if problem else "DONE", problem, llm_model, Jsonb(prompt_versions), exchange_id),
    )


def mark_deleted(conn: psycopg.Connection, user_id: str, chat_id: UUID) -> bool:
    """False if there's no such chat."""
    return bool(
        conn.execute(
            "UPDATE chats SET deleted_at = now() WHERE id = %s AND user_id = %s AND deleted_at IS NULL RETURNING id",
            (chat_id, user_id),
        ).fetchone()
    )

"""The note_comments table: what the agent says in the margin."""

from typing import Literal
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from api.prompts.store import Versions

Kind = Literal["QUESTION", "MISTAKE", "CHANGE", "REQUEST"]


class Edit(BaseModel):
    old_text: str  # the whole paragraph
    new_text: str  # empty to remove it


class NewComment(BaseModel):
    paragraph: str
    kind: Kind
    comment: str
    edits: list[Edit]
    passage: str | None


class Comment(NewComment):
    id: UUID


def list_open(conn: psycopg.Connection, note_id: UUID) -> list[Comment]:
    rows = conn.execute(
        """
        SELECT id, paragraph, kind, comment, edits, passage FROM note_comments
        WHERE note_id = %s AND status = 'OPEN' ORDER BY created_at, id
        """,
        (note_id,),
    ).fetchall()
    return [Comment(**row) for row in rows]


def replace(
    conn: psycopg.Connection,
    note_id: UUID,
    judged: list[str],
    new: list[NewComment],
    llm_model: str,
    prompt_versions: Versions,
) -> None:
    """Save the comments on the paragraphs that were just judged, in place of the ones they had."""
    for paragraph in judged:
        conn.execute(
            "DELETE FROM note_comments WHERE note_id = %s AND paragraph = %s AND status = 'OPEN'", (note_id, paragraph)
        )
    for comment in new:
        conn.execute(
            """
            INSERT INTO note_comments (note_id, paragraph, kind, comment, edits, passage, llm_model, prompt_versions)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                note_id,
                comment.paragraph,
                comment.kind,
                comment.comment,
                Jsonb([edit.model_dump() for edit in comment.edits]),
                comment.passage,
                llm_model,
                Jsonb(prompt_versions),
            ),
        )


def remove_outdated(conn: psycopg.Connection, note_id: UUID, paragraphs: list[str]) -> None:
    """Remove the open comments on paragraphs, or about to change ones, that aren't in the note anymore."""
    there = set(paragraphs)
    for comment in list_open(conn, note_id):
        if comment.paragraph not in there or any(edit.old_text not in there for edit in comment.edits):
            conn.execute("DELETE FROM note_comments WHERE id = %s", (comment.id,))


def answer(conn: psycopg.Connection, note_id: UUID, comment_id: UUID, status: str) -> bool:
    """False if there's no such open comment."""
    return bool(
        conn.execute(
            """
            UPDATE note_comments SET status = %s, updated_at = now()
            WHERE id = %s AND note_id = %s AND status = 'OPEN' RETURNING id
            """,
            (status, comment_id, note_id),
        ).fetchone()
    )

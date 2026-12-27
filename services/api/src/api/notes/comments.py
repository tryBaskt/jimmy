"""The note_comments table: what the agent says in the margin."""

from typing import Literal
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, model_validator

from api import exchanges

Kind = Literal["QUESTION", "MISTAKE", "CHANGE", "REQUEST"]


class Edit(BaseModel):
    paragraph: str
    old_text: str  # the words in it to replace, or all of it
    new_text: str  # empty to remove them

    @model_validator(mode="before")
    @classmethod
    def _add_paragraph(cls, data):
        """Edits used to be of whole paragraphs only."""
        return {"paragraph": data["old_text"]} | data if isinstance(data, dict) else data


class NewComment(BaseModel):
    paragraph: str
    quote: str  # the words in it that this is about, or all of it
    kind: Kind
    comment: str
    edits: list[Edit]
    passage: str | None


class Comment(NewComment):
    id: UUID


def list_open(conn: psycopg.Connection, note_id: UUID) -> list[Comment]:
    rows = conn.execute(
        """
        SELECT id, paragraph, COALESCE(quote, paragraph) AS quote, kind, comment, edits, passage FROM note_comments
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
    exchange: exchanges.Exchange,
) -> None:
    """Save the comments on the paragraphs that were just judged, in place of the ones they had."""
    for paragraph in judged:
        conn.execute(
            "DELETE FROM note_comments WHERE note_id = %s AND paragraph = %s AND status = 'OPEN'", (note_id, paragraph)
        )
    for comment in new:
        conn.execute(
            """
            INSERT INTO note_comments
                (note_id, paragraph, quote, kind, comment, edits, passage, llm_model, prompt_versions, exchange_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                note_id,
                comment.paragraph,
                comment.quote,
                comment.kind,
                comment.comment,
                Jsonb([edit.model_dump() for edit in comment.edits]),
                comment.passage,
                llm_model,
                Jsonb(exchange.prompt_versions),
                exchange.id,
            ),
        )


def remove_outdated(conn: psycopg.Connection, note_id: UUID, paragraphs: list[str]) -> None:
    """Remove the open comments on paragraphs, or about to change ones, that aren't in the note anymore."""
    there = set(paragraphs)
    for comment in list_open(conn, note_id):
        if comment.paragraph not in there or any(edit.paragraph not in there for edit in comment.edits):
            conn.execute("DELETE FROM note_comments WHERE id = %s", (comment.id,))


def answer(conn: psycopg.Connection, note_id: UUID, comment_id: UUID, status: str) -> bool:
    """False if there's no such open comment."""
    answered = conn.execute(
        """
        UPDATE note_comments SET status = %s, updated_at = now()
        WHERE id = %s AND note_id = %s AND status = 'OPEN' RETURNING edits, exchange_id
        """,
        (status, comment_id, note_id),
    ).fetchone()
    if answered:
        exchanges.add_outcome(conn, answered["exchange_id"], {str(comment_id): status})
    if answered and status == "ACCEPTED":
        _keep_up(conn, note_id, [Edit(**edit) for edit in answered["edits"]])
    return bool(answered)


def _keep_up(conn: psycopg.Connection, note_id: UUID, made: list[Edit]) -> None:
    """The other comments on paragraphs that were just edited stay, unless the words they're about are gone."""
    now = {}
    for edit in made:
        now[edit.paragraph] = now.get(edit.paragraph, edit.paragraph).replace(edit.old_text, edit.new_text, 1)
    for comment in list_open(conn, note_id):
        if comment.paragraph not in now and all(edit.paragraph not in now for edit in comment.edits):
            continue
        paragraph = now.get(comment.paragraph, comment.paragraph)
        edits = [
            edit.model_copy(update={"paragraph": now.get(edit.paragraph, edit.paragraph)}) for edit in comment.edits
        ]
        if comment.quote in paragraph and all(edit.old_text in edit.paragraph for edit in edits):
            conn.execute(
                "UPDATE note_comments SET paragraph = %s, quote = %s, edits = %s WHERE id = %s",
                (paragraph, comment.quote, Jsonb([edit.model_dump() for edit in edits]), comment.id),
            )
        else:
            conn.execute("DELETE FROM note_comments WHERE id = %s", (comment.id,))

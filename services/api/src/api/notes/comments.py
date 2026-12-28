"""The note_comments table: what the agent says in the margin."""

from typing import Literal
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, model_validator

from api import exchanges
from api.prompts.store import Versions
from jimmy_common import db

Kind = Literal["QUESTION", "MISTAKE", "CHANGE", "REQUEST"]
# Jimmy answers these. The comment is there from the start, and empty until then.
FOR_JIMMY = ("QUESTION", "REQUEST")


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


class Comment(NewComment):
    id: UUID
    passage: str | None = None  # what Jimmy wrote, to go after the paragraph
    answering: bool = False  # Jimmy hasn't answered yet
    problem: str | None = None  # why Jimmy didn't answer


def list_open(conn: psycopg.Connection, note_id: UUID) -> list[Comment]:
    rows = conn.execute(
        """
        SELECT c.id, c.paragraph, COALESCE(c.quote, c.paragraph) AS quote, c.kind, c.comment, c.edits, c.passage,
            COALESCE(e.status = 'PENDING', false) AS answering, e.problem
        FROM note_comments c LEFT JOIN exchanges e ON e.id = c.exchange_id
        WHERE c.note_id = %s AND c.status = 'OPEN' ORDER BY c.created_at, c.id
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
) -> list[Comment]:
    """Save the comments on the paragraphs that were just judged, in place of the ones they had. Returns the ones to give
    to Jimmy. A question he already has keeps its comment, so it isn't asked again when more is written after it."""
    spotted = {(comment.paragraph, comment.quote) for comment in new if comment.kind in FOR_JIMMY}
    has_already, for_jimmy = set(), []
    for comment in list_open(conn, note_id):
        words = (comment.paragraph, comment.quote)
        if comment.kind in FOR_JIMMY and words in spotted and not comment.problem:
            has_already.add(words)
        elif comment.paragraph in judged:
            conn.execute("DELETE FROM note_comments WHERE id = %s", (comment.id,))
    for comment in new:
        if comment.kind in FOR_JIMMY:
            if (comment.paragraph, comment.quote) in has_already:
                continue
            has_already.add((comment.paragraph, comment.quote))
        saved = conn.execute(
            """
            INSERT INTO note_comments
                (note_id, paragraph, quote, kind, comment, edits, llm_model, prompt_versions, exchange_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
            """,
            (
                note_id,
                comment.paragraph,
                comment.quote,
                comment.kind,
                comment.comment,
                Jsonb([edit.model_dump() for edit in comment.edits]),
                llm_model,
                Jsonb(exchange.prompt_versions),
                exchange.id,
            ),
        ).fetchone()
        if comment.kind in FOR_JIMMY:
            for_jimmy.append(Comment(id=saved["id"], **comment.model_dump()))
    return for_jimmy


def set_exchange(conn: psycopg.Connection, comment_id: UUID, exchange_id: UUID) -> None:
    """The one Jimmy answers it in."""
    conn.execute("UPDATE note_comments SET exchange_id = %s WHERE id = %s", (exchange_id, comment_id))


def find_open(exchange_id: UUID) -> UUID | None:
    """The comment for this question. None if the user dismissed it, or took the question out of the note."""
    with db.connect() as conn:
        found = conn.execute(
            "SELECT id FROM note_comments WHERE exchange_id = %s AND status = 'OPEN'", (exchange_id,)
        ).fetchone()
    return found["id"] if found else None


def save_answer(
    conn: psycopg.Connection,
    exchange_id: UUID,
    comment: str,
    passage: str | None,
    llm_model: str,
    prompt_versions: Versions,
) -> None:
    conn.execute(
        """
        UPDATE note_comments
        SET comment = %s, passage = %s, llm_model = %s, prompt_versions = %s, updated_at = now()
        WHERE exchange_id = %s AND status = 'OPEN'
        """,
        (comment, passage, llm_model, Jsonb(prompt_versions), exchange_id),
    )


def remove_outdated(conn: psycopg.Connection, note_id: UUID, paragraphs: list[str]) -> None:
    """Remove the open comments on paragraphs, or about to change ones, that aren't in the note anymore. One that Jimmy
    answers stays as long as the question is there, even if the rest of its paragraph changes."""
    there = set(paragraphs)
    for comment in list_open(conn, note_id):
        now = next((paragraph for paragraph in paragraphs if comment.quote in paragraph), None)
        if comment.kind in FOR_JIMMY and comment.paragraph not in there and now:
            conn.execute(
                "UPDATE note_comments SET paragraph = %s, quote = %s WHERE id = %s", (now, comment.quote, comment.id)
            )
        elif comment.paragraph not in there or any(edit.paragraph not in there for edit in comment.edits):
            conn.execute("DELETE FROM note_comments WHERE id = %s", (comment.id,))


def answer(conn: psycopg.Connection, note_id: UUID, comment_id: UUID, status: str) -> dict | None:
    """The comment, with the words it was about. None if there's no such open comment."""
    answered = conn.execute(
        """
        UPDATE note_comments SET status = %s, updated_at = now()
        WHERE id = %s AND note_id = %s AND status = 'OPEN' RETURNING edits, exchange_id, quote, comment
        """,
        (status, comment_id, note_id),
    ).fetchone()
    if answered:
        exchanges.add_outcome(conn, answered["exchange_id"], {str(comment_id): status})
    if answered and status == "ACCEPTED":
        _keep_up(conn, note_id, [Edit(**edit) for edit in answered["edits"]])
    return {"quote": answered["quote"], "comment": answered["comment"] or ""} if answered else None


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

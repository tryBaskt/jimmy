"""The note_comments table: what Jimmy says in the margin."""

from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from api import exchanges
from api.notes.edits import Edit, follow
from api.prompts.store import Versions
from jimmy_common import db


class Thought(BaseModel):
    """What the user wrote that Jimmy responds to."""

    paragraph: str
    quote: str  # the words in it that this is about, or all of it


class Comment(Thought):
    """It's there from the start, and empty until Jimmy responds."""

    id: UUID
    comment: str = ""
    edits: list[Edit] = []
    passage: str | None = None  # what Jimmy wrote, to go after the paragraph
    answering: bool = False  # Jimmy hasn't responded yet
    problem: str | None = None  # why Jimmy didn't respond


def list_open(conn: psycopg.Connection, note_id: UUID) -> list[Comment]:
    rows = conn.execute(
        """
        SELECT c.id, c.paragraph, COALESCE(c.quote, c.paragraph) AS quote, c.comment, c.edits, c.passage,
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
    thoughts: list[Thought],
    llm_model: str,
    exchange: exchanges.Exchange,
) -> list[Comment]:
    """Save an empty comment for each thought, in place of the comments on the paragraphs that were just judged. Returns
    the ones to give to Jimmy. A thought he already has keeps its comment, and one he had nothing to say about stays
    without one, so he isn't asked again when more is written after it."""
    spotted = {(thought.paragraph, thought.quote) for thought in thoughts}
    has_already, for_jimmy = set(), []
    for comment in list_open(conn, note_id):
        words = (comment.paragraph, comment.quote)
        if words in spotted and not comment.problem:
            has_already.add(words)
        elif comment.paragraph in judged:
            conn.execute("DELETE FROM note_comments WHERE id = %s", (comment.id,))
    rows = conn.execute("SELECT quote FROM note_comments WHERE note_id = %s AND status = 'QUIET'", (note_id,))
    quiet = {row["quote"] for row in rows}
    for thought in thoughts:
        if (thought.paragraph, thought.quote) in has_already or thought.quote in quiet:
            continue
        has_already.add((thought.paragraph, thought.quote))
        saved = conn.execute(
            """
            INSERT INTO note_comments (note_id, paragraph, quote, comment, llm_model, prompt_versions, exchange_id)
            VALUES (%s, %s, %s, '', %s, %s, %s) RETURNING id
            """,
            (note_id, thought.paragraph, thought.quote, llm_model, Jsonb(exchange.prompt_versions), exchange.id),
        ).fetchone()
        for_jimmy.append(Comment(id=saved["id"], **thought.model_dump()))
    return for_jimmy


def set_exchange(conn: psycopg.Connection, comment_id: UUID, exchange_id: UUID) -> None:
    """The one Jimmy responds in."""
    conn.execute("UPDATE note_comments SET exchange_id = %s WHERE id = %s", (exchange_id, comment_id))


def find_open(exchange_id: UUID) -> UUID | None:
    """The comment for this thought. None if the user dismissed it, or took the thought out of the note."""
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
    edits: list[Edit],
    written_in: str,
    llm_model: str,
    prompt_versions: Versions,
) -> None:
    """`written_in` is the paragraph as Jimmy saw it. The user may have written more in it since."""
    found = conn.execute(
        "SELECT id, paragraph FROM note_comments WHERE exchange_id = %s AND status = 'OPEN'", (exchange_id,)
    ).fetchone()
    if not found:
        return
    edits = follow(edits, written_in, found["paragraph"])
    conn.execute(
        """
        UPDATE note_comments
        SET comment = %s, passage = %s, edits = %s, llm_model = %s, prompt_versions = %s, updated_at = now()
        WHERE id = %s
        """,
        (
            comment,
            passage,
            Jsonb([edit.model_dump() for edit in edits]),
            llm_model,
            Jsonb(prompt_versions),
            found["id"],
        ),
    )


def stay_quiet(conn: psycopg.Connection, exchange_id: UUID) -> None:
    """Jimmy had nothing to say."""
    conn.execute(
        "UPDATE note_comments SET status = 'QUIET', updated_at = now() WHERE exchange_id = %s AND status = 'OPEN'",
        (exchange_id,),
    )


def remove_outdated(conn: psycopg.Connection, note_id: UUID, paragraphs: list[str]) -> None:
    """Remove the open comments on words, or about to change ones, that aren't in the note anymore. A comment stays as
    long as its words are there, even if the rest of their paragraph changes."""
    there = set(paragraphs)
    for comment in list_open(conn, note_id):
        if comment.paragraph in there:
            now, edits = comment.paragraph, comment.edits
        else:
            now = next((paragraph for paragraph in paragraphs if comment.quote in paragraph), None)
            edits = follow(comment.edits, comment.paragraph, now) if now else []
        if not now or any(edit.paragraph not in there for edit in edits):
            conn.execute("DELETE FROM note_comments WHERE id = %s", (comment.id,))
        elif now != comment.paragraph:
            conn.execute(
                "UPDATE note_comments SET paragraph = %s, quote = %s, edits = %s WHERE id = %s",
                (now, comment.quote, Jsonb([edit.model_dump() for edit in edits]), comment.id),
            )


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

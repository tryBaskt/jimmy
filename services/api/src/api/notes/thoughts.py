"""Hands thoughts in a note over to Jimmy. The agent puts what he says in the note's comments."""

from uuid import UUID

import psycopg

from api.chats import chats
from api.notes import comments
from api.notes.judge import nearest


def hand_over(
    conn: psycopg.Connection,
    user_id: str,
    note_id: UUID,
    paragraphs: list[str],
    found: list[comments.Comment],
    llm_model: str,
) -> None:
    """Call `requests.send_waiting` afterwards."""
    name = conn.execute("SELECT name FROM notes WHERE id = %s", (note_id,)).fetchone()["name"]
    chat_id = chats.find_or_create_for_note(conn, user_id, note_id, name)
    for comment in found:
        at = paragraphs.index(comment.paragraph)
        near = [{"paragraph": i + 1, "text": paragraphs[i]} for i in nearest(paragraphs, {at})]
        note = {"name": name, "paragraphs": near, "written_in": at + 1}
        exchange_id = chats.add_question(conn, user_id, chat_id, comment.quote, llm_model, note)
        comments.set_exchange(conn, comment.id, exchange_id)

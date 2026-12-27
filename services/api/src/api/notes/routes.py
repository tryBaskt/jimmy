"""The Word documents users write in Jimmy, and what the agent says about them."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from api import events
from api.chats import requests
from api.notes import agent, comments, storage
from api.plugins import llm_access
from api.search import items
from api.search import worker as search
from jimmy_common import db, plugins
from jimmy_common.service import UserId

router = APIRouter(prefix="/notes")

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255, pattern=r"^[^\x00]+$")]
Paragraph = Annotated[str, StringConstraints(max_length=50_000, pattern=r"^[^\x00]*$")]


class NamedNote(BaseModel):
    name: Name


class Note(BaseModel):
    id: UUID
    name: str
    updated_at: datetime


class NoteDetails(Note):
    url: str | None  # fetches the Word file, for 10 minutes. None if it hasn't been saved yet.
    agent_available: bool  # whether the user has the key it needs
    agent_reading: bool  # it's judging something now
    comments: list[comments.Comment]


class SaveLink(BaseModel):
    url: str
    fields: dict[str, str]  # sent to the address along with the file


class Reading(BaseModel):
    paragraphs: Annotated[list[Paragraph], Field(max_length=20_000)]  # all of them, in order
    new: Annotated[list[int], Field(max_length=20_000)]  # the positions of the ones to judge


class Answer(BaseModel):
    status: Literal["ACCEPTED", "DISMISSED"]


@router.get("")
def list_notes(user_id: UserId) -> list[Note]:
    with db.connect() as conn:
        return conn.execute(
            "SELECT id, name, updated_at FROM notes WHERE user_id = %s ORDER BY updated_at DESC", (user_id,)
        ).fetchall()


@router.post("", status_code=201)
def create_note(body: NamedNote, user_id: UserId) -> Note:
    with db.connect() as conn:
        note = conn.execute(
            "INSERT INTO notes (id, user_id, name) VALUES (%s, %s, %s) RETURNING id, name, updated_at",
            (uuid4(), user_id, body.name),
        ).fetchone()
        events.save(conn, user_id, "NOTE_CREATED", note["id"])
        return note


@router.get("/{note_id}")
def get_note(note_id: UUID, user_id: UserId) -> NoteDetails:
    note = _find(note_id, user_id)
    with db.connect() as conn:
        found = comments.list_open(conn, note_id)
    if any(comment.answering for comment in found):  # in case it was missed
        requests.send_waiting()
        requests.wake_agent()
    return NoteDetails(
        id=note_id,
        name=note["name"],
        updated_at=note["updated_at"],
        url=storage.create_open_link(note["s3_key"]) if note["s3_key"] else None,
        agent_available=_has_key(user_id),
        agent_reading=agent.is_reading(note_id),
        comments=found,
    )


@router.put("/{note_id}", status_code=204)
def rename_note(note_id: UUID, body: NamedNote, user_id: UserId) -> None:
    note = _find(note_id, user_id)
    with db.connect() as conn:
        conn.execute("UPDATE notes SET name = %s, updated_at = now() WHERE id = %s", (body.name, note_id))
        events.save(conn, user_id, "NOTE_RENAMED", note_id, old_name=note["name"], new_name=body.name)
        items.save(conn, user_id, "NOTE", note_id)
    search.send_waiting()


@router.post("/{note_id}/save-link")
def create_save_link(note_id: UUID, user_id: UserId) -> SaveLink:
    """Gives the browser a link that sends the Word file straight to S3."""
    _find(note_id, user_id)
    return SaveLink(**storage.create_save_link(storage.key_for(user_id, note_id)))


@router.post("/{note_id}/saved", status_code=204)
def mark_saved(note_id: UUID, user_id: UserId) -> None:
    """The browser calls this once S3 has the file."""
    _find(note_id, user_id)
    with db.connect() as conn:
        conn.execute(
            "UPDATE notes SET s3_key = %s, updated_at = now() WHERE id = %s",
            (storage.key_for(user_id, note_id), note_id),
        )
        items.save(conn, user_id, "NOTE", note_id)
    search.send_waiting()


@router.post("/{note_id}/read", status_code=202)
def read_note(note_id: UUID, body: Reading, user_id: UserId) -> None:
    """Have the agent judge the new paragraphs. The user's open pages hear when it's done."""
    _find(note_id, user_id)
    with db.connect() as conn:
        comments.remove_outdated(conn, note_id, body.paragraphs)
    new = {i for i in body.new if 0 <= i < len(body.paragraphs) and body.paragraphs[i].strip()}
    if new and _has_key(user_id):
        agent.start(user_id, note_id, body.paragraphs, new)


@router.put("/{note_id}/comments/{comment_id}", status_code=204)
def answer_comment(note_id: UUID, comment_id: UUID, body: Answer, user_id: UserId) -> None:
    _find(note_id, user_id)
    with db.connect() as conn:
        if not comments.answer(conn, note_id, comment_id, body.status):
            raise HTTPException(404, "No such comment")
        events.save(conn, user_id, f"COMMENT_{body.status}", note_id, comment_id=str(comment_id))


def _find(note_id: UUID, user_id: str) -> dict:
    with db.connect() as conn:
        note = conn.execute(
            "SELECT name, s3_key, updated_at FROM notes WHERE id = %s AND user_id = %s", (note_id, user_id)
        ).fetchone()
    if not note:
        raise HTTPException(404, "No such note")
    return note


def _has_key(user_id: str) -> bool:
    try:
        return bool(llm_access.key_for(user_id, agent.PLUGIN))
    except llm_access.NoKey, plugins.KeyRejected:
        return False

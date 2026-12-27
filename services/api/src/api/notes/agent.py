"""Reads what is new in a note, in the background, and tells the user's open pages when it's done. Questions and requests
go to Jimmy, who answers later.

A note is read by one thread at a time. What is written in the meantime waits, and is read together afterwards. If the
service stops in the middle, those paragraphs get no comment until they're changed again.
"""

import logging
from dataclasses import dataclass
from threading import Lock, Thread
from uuid import UUID

from api import sockets
from api.chats import requests
from api.notes import background, comments, questions
from api.notes.judge import judge
from api.plugins import llm_access
from jimmy_common import db, idle

log = logging.getLogger(__name__)

# It runs at almost every pause, on the user's key
PLUGIN, MODEL = "anthropic", "claude-haiku-5-5"
# How many paragraphs to judge in one call, so the answer can't grow too long
BATCH = 20


@dataclass
class _Reading:
    user_id: str
    paragraphs: list[str]
    new: list[str]


_lock = Lock()
_waiting: dict[UUID, _Reading] = {}
_running: set[UUID] = set()


def start(user_id: str, note_id: UUID, paragraphs: list[str], new: set[int]) -> None:
    reading = _Reading(user_id, paragraphs, list(dict.fromkeys(paragraphs[i] for i in sorted(new))))
    with _lock:
        if earlier := _waiting.get(note_id):
            reading.new = list(dict.fromkeys(earlier.new + reading.new))
        _waiting[note_id] = reading
        if note_id in _running:
            return
        _running.add(note_id)
    Thread(target=_run, args=(user_id, note_id), daemon=True).start()


def is_reading(note_id: UUID) -> bool:
    with _lock:
        return note_id in _running


def _run(user_id: str, note_id: UUID) -> None:
    with idle.busy():
        problem = None
        while True:
            with _lock:
                reading = _waiting.pop(note_id, None)
                if not reading:
                    _running.discard(note_id)
                    break
            problem = _try(note_id, reading)
        _tell(user_id, note_id, problem)


def _try(note_id: UUID, reading: _Reading) -> str | None:
    """Returns what to tell the user if it failed."""
    try:
        _read(note_id, reading)
    except tuple(llm_access.ERRORS) as error:
        return llm_access.ERRORS[type(error)]
    except llm_access.NoKey:
        return "You don't have an Anthropic key saved."
    except Exception:
        log.exception("Couldn't read a note")
        return "Something went wrong."
    return None


def _read(note_id: UUID, reading: _Reading) -> None:
    user_id, paragraphs = reading.user_id, reading.paragraphs
    api_key = llm_access.key_for(user_id, PLUGIN)
    model = llm_access.ResearchModel(user_id=user_id, plugin_id=PLUGIN, api_key=api_key, model=MODEL)
    known = background.load(user_id)
    with db.connect() as conn:  # the reading before this one may have commented on paragraphs that changed meanwhile
        comments.remove_outdated(conn, note_id, paragraphs)
    # Some may have been rewritten or removed while they waited
    new = [paragraphs.index(text) for text in reading.new if text in paragraphs]
    for start_at in range(0, len(new), BATCH):
        batch = set(new[start_at : start_at + BATCH])
        judgement = judge(model, paragraphs, batch, known)
        with db.connect() as conn:
            judged = [paragraphs[i] for i in batch]
            asked = comments.replace(conn, note_id, judged, judgement.comments, model.model, judgement.exchange)
            if asked:
                questions.ask(conn, user_id, note_id, paragraphs, asked, llm_access.jimmy_model_name(user_id))
        if asked:
            requests.send_waiting()
            requests.wake_agent()


def _tell(user_id: str, note_id: UUID, problem: str | None) -> None:
    try:
        sockets.send(user_id, {"note_id": str(note_id), "problem": problem})
    except Exception:
        log.exception("Couldn't tell the user's pages about a note")

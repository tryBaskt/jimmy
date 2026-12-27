"""Kimi K3 decides whether a watchlist idea can be researched, and names it."""

import textwrap

from pydantic import BaseModel

from api import kimi
from api.exchanges import Exchange
from api.prompts import store

NAME_LENGTH = 20


class NotAnIdea(Exception):
    """Kimi refused the idea. The message is its reason, written for the user."""


class Answer(BaseModel):
    valid: bool
    reason: str
    name: str


def name_idea(
    user_id: str, description: str, counts: str | None, does_not_count: str | None
) -> tuple[str, store.Versions]:
    """Return a name for the idea, or raise if it isn't one."""
    prompt = store.load("check_and_name_idea")
    idea = {"idea": description, "counts": counts, "does_not_count": does_not_count}
    exchange = Exchange("WATCHLIST", store.versions(prompt))
    answer = kimi.ask(user_id, "IDEA_CHECK", prompt.fill(name_length=NAME_LENGTH), idea, Answer, exchange)
    if not answer.valid:
        raise NotAnIdea(answer.reason.strip() or "This isn't something research could be about.")
    name = _shorten(answer.name)
    if not name:
        raise kimi.KimiUnavailable("It accepted an idea without naming it")
    return name, store.versions(prompt)


def _shorten(name: str) -> str:
    """Models miscount characters, so cut a long name at the last whole word that fits."""
    name = " ".join(name.split()).rstrip(".")
    return textwrap.shorten(name, NAME_LENGTH, placeholder="") or name[:NAME_LENGTH]

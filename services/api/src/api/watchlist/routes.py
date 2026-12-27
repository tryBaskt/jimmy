"""The ideas a user wants to watch for in new research."""

from concurrent.futures import ThreadPoolExecutor
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.types.json import Jsonb
from pydantic import AfterValidator, BaseModel, StringConstraints

from api import events, kimi
from api.plugins import llm_access
from api.prompts import store
from api.search import items
from api.search import worker as search
from api.watchlist import idea_check
from api.watchlist_checks import checks, worker
from jimmy_common import db
from jimmy_common.service import UserId

router = APIRouter(prefix="/watchlist")

Detail = Annotated[
    str | None,
    StringConstraints(strip_whitespace=True, max_length=1000),
    AfterValidator(lambda text: text or None),
]


class NewIdea(BaseModel):
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    counts: Detail = None
    does_not_count: Detail = None
    llm_model: str  # checks research papers for this idea


class Idea(NewIdea):
    id: UUID
    name: str


COLUMNS = "id, name, description, counts, does_not_count, llm_model"


@router.get("")
def list_ideas(user_id: UserId) -> list[Idea]:
    with db.connect() as conn:
        return conn.execute(
            f"SELECT {COLUMNS} FROM research_watchlist"
            " WHERE user_id = %s AND status = 'ACTIVE' ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()


@router.post("", status_code=201)
def add_idea(body: NewIdea, user_id: UserId) -> Idea:
    """Check the idea and that the user's keys can use the model, then name the idea and save it.

    Every paper the user already has is then checked against it, in the background.
    """
    with ThreadPoolExecutor() as pool:
        access = pool.submit(llm_access.list_models, user_id)
        name = pool.submit(idea_check.name_idea, user_id, body.description, body.counts, body.does_not_count)
    access = access.result()
    if body.llm_model not in [model.id for model in access.models]:
        if access.unavailable:
            raise HTTPException(502, "Couldn't check the model")
        raise HTTPException(409, "The user's keys can't use this model right now")
    try:
        name, prompt_versions = name.result()
    except idea_check.NotAnIdea as refusal:
        raise HTTPException(400, str(refusal))
    except kimi.KimiUnavailable, store.PromptUnavailable:
        raise HTTPException(502, "Couldn't check the idea")
    with db.connect() as conn:
        checks.lock_user(conn, user_id)
        idea = conn.execute(
            "INSERT INTO research_watchlist (user_id, name, description, counts, does_not_count, llm_model, prompt_versions)"
            f" VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING {COLUMNS}",
            (
                user_id,
                name,
                body.description,
                body.counts,
                body.does_not_count,
                body.llm_model,
                Jsonb(prompt_versions),
            ),
        ).fetchone()
        checks.add_for_idea(conn, user_id, idea["id"])
        events.save(conn, user_id, "IDEA_ADDED", idea["id"])
        items.save(conn, user_id, "WATCHLIST", idea["id"])
    worker.send_waiting()
    search.send_waiting()
    return idea


@router.delete("/{idea_id}", status_code=204)
def remove_idea(idea_id: UUID, user_id: UserId) -> None:
    """Mark the idea INACTIVE, and its checks WATCHLIST_DELETED."""
    with db.connect() as conn:
        checks.lock_user(conn, user_id)
        removed = conn.execute(
            "UPDATE research_watchlist SET status = 'INACTIVE', updated_at = now()"
            " WHERE id = %s AND user_id = %s AND status = 'ACTIVE' RETURNING name",
            (idea_id, user_id),
        ).fetchone()
        if removed:
            checks.mark_idea_deleted(conn, idea_id)
            items.delete(conn, "WATCHLIST", idea_id)
            events.save(conn, user_id, "IDEA_REMOVED", idea_id, name=removed["name"])

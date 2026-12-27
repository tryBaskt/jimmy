"""What users do in Jimmy, such as adding or opening a paper. Jimmy learns about them from it (`learning/`).

Most actions are saved by the request that does them. The website reports the ones that no request does.
"""

from typing import Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from jimmy_common import db
from jimmy_common.service import UserId

router = APIRouter(prefix="/events")

# What the website reports, with the table each item is in
OPENED = {
    "PAPER_OPENED": "research_papers",
    "PAPER_SOURCE_OPENED": "research_papers",
    "PROFILE_OPENED": "portfolios",
    "NOTE_OPENED": "notes",
}


class Opened(BaseModel):
    action: Literal[*OPENED]
    item_id: UUID


def save(conn: psycopg.Connection, user_id: str, action: str, item_id: UUID, **details: str) -> None:
    """Call this in the same transaction as the action, so that neither is saved without the other."""
    conn.execute(
        "INSERT INTO events (user_id, action, item_id, details) VALUES (%s, %s, %s, %s)",
        (user_id, action, item_id, Jsonb(details)),
    )


@router.post("", status_code=204)
def save_opened(body: Opened, user_id: UserId) -> None:
    with db.connect() as conn:
        if not conn.execute(
            f"SELECT 1 FROM {OPENED[body.action]} WHERE id = %s AND user_id = %s", (body.item_id, user_id)
        ).fetchone():
            raise HTTPException(404, "No such item")
        save(conn, user_id, body.action, body.item_id)

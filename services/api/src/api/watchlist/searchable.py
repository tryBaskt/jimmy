"""Lets Jimmy search watchlist ideas. Each is one passage."""

from uuid import UUID

from api.search.feature import Feature, Opened
from api.search.passages import Content, Passage
from jimmy_common import db
from jimmy_common.plugins.tools import Tool, parameters


def read(idea_id: UUID) -> Content | None:
    with db.connect() as conn:
        idea = conn.execute(
            """
            SELECT name, description, counts, does_not_count, created_at FROM research_watchlist
            WHERE id = %s AND status = 'ACTIVE'
            """,
            (idea_id,),
        ).fetchone()
    if not idea:
        return None
    lines = [idea["name"], idea["description"]]
    lines += [f"What counts: {idea['counts']}"] if idea["counts"] else []
    lines += [f"What doesn't count: {idea['does_not_count']}"] if idea["does_not_count"] else []
    passage = Passage("\n".join(lines), "the whole idea", written_by="USER", about_user=True)
    return Content(idea["name"], idea["created_at"].date(), [passage])


def open_idea(user_id: str, idea_id: UUID) -> Opened | None:
    with db.connect() as conn:
        mine = conn.execute(
            "SELECT 1 FROM research_watchlist WHERE id = %s AND user_id = %s", (idea_id, user_id)
        ).fetchone()
    idea = read(idea_id) if mine else None
    return Opened(idea.name, idea.passages[0].text) if idea else None


def list_ideas(user_id: str) -> list[dict]:
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT id, name, description, counts, does_not_count, created_at::date AS added FROM research_watchlist
            WHERE user_id = %s AND status = 'ACTIVE' ORDER BY created_at DESC
            """,
            (user_id,),
        ).fetchall()


FEATURE = Feature(
    type="WATCHLIST",
    called="watchlist idea",
    about="about_watchlist",
    count="SELECT count(*) FROM research_watchlist WHERE user_id = %s AND status = 'ACTIVE'",
    read=read,
    open=open_idea,
    lookups=(
        Tool(
            "list_ideas",
            "Lists every idea on the user's watchlist, newest first.",
            parameters(),
            list_ideas,
            "Looking at your watchlist",
        ),
    ),
)

"""Lets Jimmy search watchlist ideas. Each is one passage."""

from uuid import UUID

from api.search.passages import Content, Passage
from jimmy_common import db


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

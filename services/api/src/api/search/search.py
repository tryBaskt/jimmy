"""Finds the passages that best answer a question, by meaning and by exact words, in one user's items."""

import re
from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from api import titan
from api.search.items import Type
from jimmy_common import db

MOST = 10
# How many to take from each kind of search, before the best are picked
CANDIDATES = 50
# Two passages that share this much of their words say the same thing
SAME = 0.8


class Found(BaseModel):
    type: Type
    source_id: UUID  # the paper, note, idea, or portfolio it's in
    name: str
    place: str
    item_date: date
    written_by: Literal["USER", "SOMEONE_ELSE", "JIMMY"]
    text: str


def search(user_id: str, question: str, types: list[Type] | None = None) -> list[Found]:
    """Up to MOST passages, newest first, from items of these types, or of any. Raises titan.TitanUnavailable."""
    [vector] = titan.embed([question])
    with db.connect() as conn:
        # A passage's score is higher the nearer it is to the top of each list. 60 is the usual constant for this, and
        # keeps the first few places from counting for too much.
        rows = conn.execute(
            """
            WITH question AS (
                SELECT %(vector)s::vector AS vector,
                       replace(plainto_tsquery('english', %(question)s)::text, '&', '|')::tsquery AS words
            ), searched AS (
                SELECT p.id, p.vector, p.words FROM passages p JOIN items i ON i.id = p.item_id
                WHERE p.user_id = %(user_id)s AND (%(types)s::text[] IS NULL OR i.type = ANY(%(types)s::text[]))
            ), by_meaning AS (
                SELECT p.id, row_number() OVER (ORDER BY p.vector <=> q.vector) AS place
                FROM searched p, question q
                ORDER BY place LIMIT %(candidates)s
            ), by_words AS (
                SELECT p.id, row_number() OVER (ORDER BY ts_rank_cd(p.words, q.words) DESC) AS place
                FROM searched p, question q WHERE p.words @@ q.words
                ORDER BY place LIMIT %(candidates)s
            ), scores AS (
                SELECT id, sum(1.0 / (60 + place)) AS score
                FROM (SELECT * FROM by_meaning UNION ALL SELECT * FROM by_words) places GROUP BY id
            )
            SELECT i.type, i.source_id, i.name, p.place, p.item_date, p.written_by, p.text
            FROM scores s JOIN passages p ON p.id = s.id JOIN items i ON i.id = p.item_id
            ORDER BY s.score DESC, p.item_date DESC, p.id
            """,
            {
                "vector": vector,
                "question": question,
                "user_id": user_id,
                "types": types or None,
                "candidates": CANDIDATES,
            },
        ).fetchall()
    best: list[Found] = []
    for row in rows:
        found = Found(**row)
        if len(best) < MOST and not any(_same(found.text, other.text) for other in best):
            best.append(found)
    return sorted(best, key=lambda found: found.item_date, reverse=True)


def _same(one: str, other: str) -> bool:
    words, others = (set(re.findall(r"\w+", text.lower())) for text in (one, other))
    return len(words & others) >= SAME * len(words | others)

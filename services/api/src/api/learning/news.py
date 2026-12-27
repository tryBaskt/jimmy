"""What's new about a user since their last review: what they did, what they asked Jimmy, and what they wrote, in any feature."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime

from api import exchanges
from api.learning.profile import Evidence
from api.search.features import FEATURES
from jimmy_common import db

# Newer things wait for the next review, so that a question has its answer by then
MINUTES = 15

MAX_CHARACTERS = 2_000
ANSWER_CHARACTERS = 1_000
EVIDENCE_CHARACTERS = 200


@dataclass(frozen=True)
class News:
    """One thing the user did, asked, or wrote."""

    created_at: datetime
    data: dict  # what the model sees
    evidence: Evidence


def list_users() -> list[str]:
    """Everyone with something new."""
    with db.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT DISTINCT new.user_id FROM (
                SELECT user_id, created_at FROM events
                UNION ALL SELECT user_id, created_at FROM passages WHERE about_user
                UNION ALL SELECT e.user_id, e.created_at FROM exchanges e JOIN chats c ON c.id = e.chat_id
                    WHERE e.status = 'DONE' AND c.deleted_at IS NULL
            ) new
            LEFT JOIN user_reviews r ON r.user_id = new.user_id
            WHERE (r.user_id IS NULL OR new.created_at > r.reviewed_until)
              AND new.created_at <= now() - interval '{MINUTES} minutes'
            """
        ).fetchall()
    return [row["user_id"] for row in rows]


def load(user_id: str) -> tuple[list[News], str]:
    """Oldest first, with the time that it goes up to."""
    with db.connect() as conn:
        times = conn.execute(
            f"""
            SELECT (now() - interval '{MINUTES} minutes')::text AS until,
                coalesce((SELECT reviewed_until FROM user_reviews WHERE user_id = %s), 'epoch')::text AS since
            """,
            (user_id,),
        ).fetchone()
        period = (user_id, times["since"], times["until"])
        actions = conn.execute(
            """
            SELECT e.action, e.item_id, e.details, e.created_at, i.name,
                (SELECT text FROM passages p WHERE p.item_id = i.id AND p.written_by = 'SOMEONE_ELSE'
                 ORDER BY p.place LIMIT 1) AS from_its_start
            FROM events e LEFT JOIN items i ON i.source_id = e.item_id AND i.user_id = e.user_id
            WHERE e.user_id = %s AND e.created_at > %s::timestamptz AND e.created_at <= %s::timestamptz
            """,
            period,
        ).fetchall()
        questions = conn.execute(
            """
            SELECT e.id, e.s3_key, e.created_at FROM exchanges e JOIN chats c ON c.id = e.chat_id
            WHERE e.user_id = %s AND e.created_at > %s::timestamptz AND e.created_at <= %s::timestamptz
              AND e.status = 'DONE' AND c.deleted_at IS NULL
            """,
            period,
        ).fetchall()
        passages = conn.execute(
            """
            SELECT i.type, i.source_id, i.name, p.place, p.text, p.written_by, p.item_date, p.created_at
            FROM passages p JOIN items i ON i.id = p.item_id
            WHERE p.user_id = %s AND p.created_at > %s::timestamptz AND p.created_at <= %s::timestamptz AND p.about_user
            """,
            period,
        ).fetchall()
    with ThreadPoolExecutor() as pool:
        asked = list(pool.map(lambda row: exchanges.read(row["s3_key"]), questions))
    news = [_from_action(row) for row in actions]
    news += [_from_question(row, content) for row, content in zip(questions, asked)]
    news += [_from_passage(row) for row in passages]
    return sorted(news, key=lambda one: one.created_at), times["until"]


def finish(user_id: str, until: str) -> None:
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO user_reviews (user_id, reviewed_until) VALUES (%s, %s::timestamptz)
            ON CONFLICT (user_id) DO UPDATE SET reviewed_until = excluded.reviewed_until
            """,
            (user_id, until),
        )


def _from_action(row: dict) -> News:
    # PAPER_OPENED is an opened paper
    *item, done = row["action"].lower().split("_")
    what = " ".join([done, *item]).removesuffix("s")
    ids = [value for name, value in row["details"].items() if name.endswith("_id")]  # such as a comment's, in a note
    details = {name: value for name, value in row["details"].items() if not name.endswith("_id")}
    text = ", ".join(filter(None, [row["name"], *details.values()]))
    data = {"name": row["name"], **details, "from_its_start": row["from_its_start"]}
    return _news(row["created_at"], what, ids[0] if ids else row["item_id"], text, data)


def _from_question(row: dict, content: dict) -> News:
    question = content["question"]
    data = {"text": question, "jimmy_answered": (content["answer"] or "")[:ANSWER_CHARACTERS]}
    return _news(row["created_at"], "question", row["id"], question, data)


def _from_passage(row: dict) -> News:
    what = FEATURES[row["type"]].called
    data = {"name": row["name"], "place": row["place"], "written_by": row["written_by"], "text": row["text"]}
    return _news(row["created_at"], what, row["source_id"], row["text"], data, row["item_date"])


def _news(created_at: datetime, what: str, id: object, text: str, data: dict, day=None) -> News:
    day = day or created_at.date()
    data = {name: value[:MAX_CHARACTERS] for name, value in data.items() if value}
    return News(
        created_at,
        {"what": what, "date": str(day)} | data,
        Evidence(what=what, key=f"{what} {id}", date=day, text=text[:EVIDENCE_CHARACTERS]),
    )

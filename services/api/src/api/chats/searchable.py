"""Lets Jimmy search past chats. Each question is one passage, with its answer."""

from uuid import UUID

from api.chats import chats
from api.search.feature import Feature, Opened
from api.search.passages import Content, Passage
from jimmy_common import db
from jimmy_common.plugins.tools import Tool, date_parameter, parameters

# Titan takes up to 50,000 characters
MAX_CHARACTERS = 20_000
MAX_CHATS = 50


def read(chat_id: UUID) -> Content | None:
    with db.connect() as conn:
        chat = conn.execute(
            "SELECT name, created_at FROM chats WHERE id = %s AND deleted_at IS NULL", (chat_id,)
        ).fetchone()
    if not chat:
        return None
    passages = [
        Passage(
            _describe(question)[:MAX_CHARACTERS],
            f"question {number}",
            written_by="JIMMY",
            about_user=False,  # Jimmy learns about the user from the exchange itself
            item_date=question.created_at.date(),
        )
        for number, question in enumerate(chats.list_questions(chat_id, answered_only=True), 1)
    ]
    return Content(chat["name"], chat["created_at"].date(), passages)


def open_chat(user_id: str, chat_id: UUID) -> Opened | None:
    if not (chat := chats.find(user_id, chat_id)):
        return None
    questions = chats.list_questions(chat_id, answered_only=True)
    return Opened(chat.name, "\n\n".join(f"{q.created_at:%Y-%m-%d}\n{_describe(q)}" for q in questions))


def _describe(question: chats.Question) -> str:
    return f"The user asked: {question.question}\n\nJimmy answered: {question.answer}"


def list_chats(user_id: str, start: str | None = None, end: str | None = None) -> list[dict]:
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT id, name, created_at::date AS started, updated_at::date AS last_used FROM chats
            WHERE user_id = %s AND deleted_at IS NULL
              AND (%s::date IS NULL OR updated_at::date >= %s::date)
              AND (%s::date IS NULL OR created_at::date <= %s::date)
            ORDER BY updated_at DESC LIMIT %s
            """,
            (user_id, start, start, end, end, MAX_CHATS),
        ).fetchall()


FEATURE = Feature(
    type="CHAT",
    called="chat",
    about="about_chats",
    count="SELECT count(*) FROM chats WHERE user_id = %s AND deleted_at IS NULL",
    read=read,
    open=open_chat,
    lookups=(
        Tool(
            "list_chats",
            f"Lists the user's past chats with you, last used first, at most {MAX_CHATS}. A chat is named after its first "
            "question, or after the note its questions were asked in. Use it for questions about when something was discussed.",
            parameters(start=date_parameter("Used on or after"), end=date_parameter("Started on or before")),
            list_chats,
            "Looking at your past chats",
        ),
    ),
)

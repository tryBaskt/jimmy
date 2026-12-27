"""Chats with Jimmy. The agent answers in its own service, and tells the user's open pages when it has."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints

from api.chats import chats, requests
from api.plugins import llm_access
from api.search import items
from jimmy_common import db
from jimmy_common.service import UserId

router = APIRouter(prefix="/chats")


class NewQuestion(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10_000)]


class Asked(BaseModel):
    chat_id: UUID
    question_id: UUID


class ChatDetails(chats.Chat):
    questions: list[chats.Question]


@router.get("")
def list_chats(user_id: UserId) -> list[chats.Chat]:
    """Jimmy's page asks for this when it opens, so the agent is started, ready for a question."""
    requests.wake_agent()
    return chats.list_for_user(user_id)


@router.post("", status_code=201)
def start_chat(body: NewQuestion, user_id: UserId) -> Asked:
    return _ask(user_id, None, body.question)


@router.get("/{chat_id}")
def open_chat(chat_id: UUID, user_id: UserId) -> ChatDetails:
    chat = _find(user_id, chat_id)
    questions = chats.list_questions(chat_id)
    if any(question.status == "PENDING" for question in questions):  # in case it was missed
        requests.send_waiting()
        requests.wake_agent()
    return ChatDetails(**chat.model_dump(), questions=questions)


@router.post("/{chat_id}/questions", status_code=201)
def ask(chat_id: UUID, body: NewQuestion, user_id: UserId) -> Asked:
    _find(user_id, chat_id)
    return _ask(user_id, chat_id, body.question)


@router.delete("/{chat_id}", status_code=204)
def delete_chat(chat_id: UUID, user_id: UserId) -> None:
    with db.connect() as conn:
        if not chats.mark_deleted(conn, user_id, chat_id):
            raise HTTPException(404, "No such chat")
        items.delete(conn, "CHAT", chat_id)


def _find(user_id: str, chat_id: UUID) -> chats.Chat:
    if not (chat := chats.find(user_id, chat_id)):
        raise HTTPException(404, "No such chat")
    return chat


def _ask(user_id: str, chat_id: UUID | None, question: str) -> Asked:
    if not (llm_model := llm_access.model_name_for(user_id, "JIMMY")):
        raise HTTPException(409, "The user has no Anthropic or OpenAI key")
    with db.connect() as conn:
        chat_id = chat_id or chats.create(conn, user_id, question)
        question_id = chats.add_question(conn, user_id, chat_id, question, llm_model)
    requests.send_waiting()
    requests.wake_agent()
    return Asked(chat_id=chat_id, question_id=question_id)

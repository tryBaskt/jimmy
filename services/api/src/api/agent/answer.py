"""Answers one question: tells the model about Jimmy, the app, and the user, and lets it use its tools."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic import BaseModel, ValidationError

from api.agent.tools import Toolbox
from api.chats import chats
from api.plugins import llm_access
from api.prompts import store
from api.search.features import FEATURES
from jimmy_common import db, plugins

# How many times it can use tools, counting the first, before it has to answer with what it has
ROUNDS = 3
# How many of the chat's latest questions and answers go along with a new question
HISTORY = 10

ANSWER_FORMAT = {
    "type": "object",
    "properties": {
        "answer": {"type": "string", "description": "In Markdown"},
        "sources": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"source": {"type": "integer"}, "quote": {"type": "string"}},
                "required": ["source", "quote"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["answer", "sources"],
    "additionalProperties": False,
}


class _Cited(BaseModel):
    source: int
    quote: str


class _Answer(BaseModel):
    answer: str
    sources: list[_Cited]


@dataclass(frozen=True)
class Answer:
    text: str
    sources: list[chats.Source]
    prompt_versions: store.Versions
    steps: dict  # everything else the model got


def answer(model: llm_access.ResearchModel, question: str, history: list[chats.Question], asked_from: str) -> Answer:
    """Raises any of the errors in llm_access.ERRORS."""
    introduction = store.load("introduce_jimmy")
    about = [store.load(feature.about) for feature in FEATURES.values()]
    instructions = introduction.fill(rounds=ROUNDS, features="\n\n".join(prompt.text for prompt in about))
    text = json.dumps(
        {"about_the_user": _snapshot(model.user_id, asked_from), "question": question}, ensure_ascii=False, default=str
    )
    earlier = [(q.question, q.answer) for q in history]
    toolbox = Toolbox(model.user_id)
    reply = plugins.ask_with_tools(
        model.plugin_id,
        model.api_key,
        model.model,
        instructions,
        earlier,
        text,
        toolbox.tools,
        toolbox.run,
        ROUNDS,
        ANSWER_FORMAT,
    )
    try:
        written = _Answer.model_validate_json(reply)
    except ValidationError as error:
        raise plugins.ProviderUnavailable from error
    sources = []
    for cited in written.sources:
        source = toolbox.cite(cited.source, cited.quote)
        if source and source not in sources:
            sources.append(source)
    return Answer(
        text=written.answer,
        sources=sources,
        prompt_versions=store.versions(introduction, *about),
        steps={"instructions": instructions, "history": earlier, "text": text, "calls": toolbox.calls, "reply": reply},
    )


def _snapshot(user_id: str, asked_from: str) -> dict:
    with db.connect() as conn:
        counts = {type: conn.execute(f.count, (user_id,)).fetchone()["count"] for type, f in FEATURES.items()}
        portfolios = conn.execute(
            "SELECT id, name FROM portfolios WHERE user_id = %s ORDER BY created_at", (user_id,)
        ).fetchall()
    connected = llm_access.connected_plugins(user_id)
    return {
        "today": datetime.now(UTC).date(),
        "how_many_they_have": counts,
        "portfolios": portfolios,
        "connected_providers": [name for name, is_connected in connected.items() if is_connected],
        "providers_not_connected": [name for name, is_connected in connected.items() if not is_connected],
        "asked_from": asked_from,
    }

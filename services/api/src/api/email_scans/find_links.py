"""The user's own model picks out the links in an email that lead to research."""

import json
from urllib.parse import urlsplit

from pydantic import BaseModel

from api.email_scans.parse import Email
from api.exchanges import Exchange
from api.plugins import llm_access
from api.prompts import store
from jimmy_common import plugins

MAX_CHARACTERS = 100_000

ANSWER_FORMAT = {
    "type": "object",
    "properties": {
        "papers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"link": {"type": "integer"}, "title": {"type": "string"}},
                "required": ["link", "title"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["papers"],
    "additionalProperties": False,
}


class _Paper(BaseModel):
    link: int
    title: str


class _Answer(BaseModel):
    papers: list[_Paper]


def find_links(model: llm_access.ResearchModel, email: Email) -> tuple[list[tuple[str, str]], store.Versions]:
    """Each link to a report, with a file name for it. Raises any of the errors in llm_access.ERRORS."""
    if not email.links:
        return [], {}
    prompt = store.load("find_research_links_in_email")
    question = {
        "subject": email.subject,
        "sender": email.sender,
        "text": email.text[:MAX_CHARACTERS],
        "links": {number: urlsplit(url).netloc for number, url in enumerate(email.links, 1)},
    }
    exchange = Exchange("EMAIL_SCANS", store.versions(prompt), leave_out=("question",))
    text = model.ask(prompt.text, json.dumps(question, ensure_ascii=False), ANSWER_FORMAT, exchange)
    try:
        answer = _Answer.model_validate_json(text)
    except ValueError as error:
        raise plugins.ProviderUnavailable from error
    found = {}
    for paper in answer.papers:
        if 1 <= paper.link <= len(email.links):
            title = " ".join(paper.title.replace("\0", "").split())[:150] or email.subject[:150] or "Research paper"
            found.setdefault(email.links[paper.link - 1], f"{title}.pdf")
    return list(found.items()), store.versions(prompt)

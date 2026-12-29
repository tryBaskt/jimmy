"""Kimi K3 decides whether an uploaded file is a research paper, and finds its name."""

from pydantic import BaseModel

from api import kimi
from api.exchanges import Exchange
from api.prompts import store

# Enough to tell, and quick to read
MAX_PAGES = 4
MAX_CHARACTERS = 8_000


class NotResearch(Exception):
    """Kimi refused the file. The message is its reason, written for the user."""

    def __init__(self, reason: str, prompt_versions: store.Versions):
        super().__init__(reason)
        self.prompt_versions = prompt_versions


class Answer(BaseModel):
    is_research: bool
    reason: str
    research_paper_name: str


def check_paper(user_id: str, file_name: str, pages: list[str]) -> tuple[str | None, store.Versions]:
    """Return its name, if Kimi gave one, and the prompt used. Raise if it isn't a research paper."""
    prompt = store.load("check_is_research_paper")
    text = "\n\n".join([page for page in pages if page][:MAX_PAGES])[:MAX_CHARACTERS]
    data = {"file_name": file_name, "pages": len(pages), "text": text}
    exchange = Exchange("RESEARCH_PAPERS", store.versions(prompt), leave_out=("question",))
    answer = kimi.ask(user_id, "PAPER_CHECK", prompt.text, data, Answer, exchange)
    if not answer.is_research:
        raise NotResearch(answer.reason.strip() or "This isn't a research paper.", store.versions(prompt))
    return " ".join(answer.research_paper_name.split()) or None, store.versions(prompt)

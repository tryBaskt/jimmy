"""Asks the user's model which thoughts in the new paragraphs are finished, and could use a response. Jimmy responds to
those."""

from pydantic import BaseModel

from api.exchanges import Exchange
from api.notes.background import Background
from api.notes.comments import Thought
from api.plugins import llm_access
from api.portfolios.answers import ask
from api.prompts import store

# With a longer note, the model only sees the paragraphs nearest to the new ones
MAX_NOTE_CHARS = 60_000


class _Thought(BaseModel):
    paragraph: int
    quote: str
    reason: str  # before the rest, so that the model thinks first
    finished: bool
    could_use_a_response: bool


class _Answer(BaseModel):
    thoughts: list[_Thought]


class Judgement(BaseModel):
    thoughts: list[Thought]
    exchange: Exchange  # the one they came from


def judge(model: llm_access.ResearchModel, paragraphs: list[str], new: set[int], background: Background) -> Judgement:
    """`new` has the positions of the paragraphs to judge. Raises any of the errors in llm_access.ERRORS."""
    prompt = store.load("find_thoughts_in_note")
    data = {
        "portfolios": background.portfolios,
        "watchlist": background.watchlist,
        "papers": background.papers,
        "document": [{"paragraph": i + 1, "text": paragraphs[i], "new": i in new} for i in nearest(paragraphs, new)],
    }
    exchange = Exchange("NOTES", store.versions(prompt))
    answer = ask(model, prompt.text, data, _Answer, exchange)
    thoughts = []
    for found in answer.thoughts:
        if found.paragraph - 1 not in new or not (found.finished and found.could_use_a_response):
            continue
        paragraph, quote = paragraphs[found.paragraph - 1], found.quote.strip()
        thoughts.append(Thought(paragraph=paragraph, quote=quote if quote and quote in paragraph else paragraph))
    return Judgement(thoughts=thoughts, exchange=exchange)


def nearest(paragraphs: list[str], new: set[int]) -> list[int]:
    """The positions of the paragraphs that fit, in order: the new ones, then the ones closest to them."""
    written = [i for i, text in enumerate(paragraphs) if text.strip()]
    kept, size = [], 0
    for i in sorted(written, key=lambda i: min(abs(i - n) for n in new)):
        size += len(paragraphs[i])
        if size > MAX_NOTE_CHARS and i not in new:
            break
        kept.append(i)
    return sorted(kept)

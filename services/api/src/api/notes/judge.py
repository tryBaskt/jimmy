"""Asks the user's model which new paragraphs need a comment in the margin, and what it should say."""

from typing import Literal

from pydantic import BaseModel

from api.exchanges import Exchange
from api.notes.background import MAX_PAPERS, Background
from api.notes.comments import Edit, NewComment
from api.plugins import llm_access
from api.portfolios.answers import ask
from api.prompts import store

# With a longer note, the model only sees the paragraphs nearest to the new ones
MAX_NOTE_CHARS = 60_000


class _Edit(BaseModel):
    paragraph: int
    old_text: str
    new_text: str


class _Verdict(BaseModel):
    paragraph: int
    quote: str
    reason: str  # before the kind, so that the model thinks first
    finished: bool
    kind: Literal["REQUEST", "QUESTION", "CHANGE", "MISTAKE", "NONE"]
    comment: str
    edits: list[_Edit]
    passage: str


class _Answer(BaseModel):
    papers_to_read: list[int]
    verdicts: list[_Verdict]


class Judgement(BaseModel):
    comments: list[NewComment]
    exchange: Exchange  # the one they came from


def judge(model: llm_access.ResearchModel, paragraphs: list[str], new: set[int], background: Background) -> Judgement:
    """`new` has the positions of the paragraphs to judge. Raises any of the errors in llm_access.ERRORS."""
    prompt = store.load("comment_on_new_paragraphs")
    instructions = prompt.fill(max_papers=MAX_PAPERS)
    data = {
        "portfolios": background.portfolios,
        "watchlist": background.watchlist,
        "papers": [{"paper": number, "name": paper.name} for number, paper in enumerate(background.papers, 1)],
        "papers_read": [],
        "document": [{"paragraph": i + 1, "text": paragraphs[i], "new": i in new} for i in _nearest(paragraphs, new)],
    }
    exchange = Exchange("NOTES", store.versions(prompt))
    answer = ask(model, instructions, data, _Answer, exchange)
    if wanted := background.read(answer.papers_to_read):
        exchange = Exchange("NOTES", store.versions(prompt))
        answer = ask(model, instructions, data | {"papers_read": wanted}, _Answer, exchange)
    verdicts = [verdict for verdict in answer.verdicts if verdict.paragraph - 1 in new]
    comments = [comment for verdict in verdicts if (comment := _comment(verdict, paragraphs))]
    return Judgement(comments=comments, exchange=exchange)


def _comment(verdict: _Verdict, paragraphs: list[str]) -> NewComment | None:
    if not verdict.finished or verdict.kind == "NONE":
        return None
    edits = _edits(verdict.edits, paragraphs) if verdict.kind in ("MISTAKE", "CHANGE") else []
    lines = verdict.passage.splitlines() if verdict.kind == "REQUEST" else []
    passage = "\n".join(line.strip() for line in lines if line.strip())
    text = verdict.comment.strip()
    if not (text or edits or passage):
        return None
    paragraph, quote = paragraphs[verdict.paragraph - 1], verdict.quote.strip()
    return NewComment(
        paragraph=paragraph,
        quote=quote if quote and quote in paragraph else paragraph,
        kind=verdict.kind,
        comment=text,
        edits=edits,
        passage=passage or None,
    )


def _edits(suggested: list[_Edit], paragraphs: list[str]) -> list[Edit]:
    """The ones that can be made, one after the other."""
    edits, now = [], {}
    for edit in suggested:
        if not 1 <= edit.paragraph <= len(paragraphs):
            continue
        paragraph = paragraphs[edit.paragraph - 1]
        text = now.get(paragraph, paragraph)
        old, new = edit.old_text.strip() or text, " ".join(edit.new_text.split())
        if not text.strip() or old not in text or old == new:
            continue
        if not new and old != text:  # along with a space next to it
            old = next((wider for wider in (f"{old} ", f" {old}") if wider in text), old)
        now[paragraph] = text.replace(old, new, 1)
        edits.append(Edit(paragraph=paragraph, old_text=old, new_text=new))
    return edits


def _nearest(paragraphs: list[str], new: set[int]) -> list[int]:
    """The positions of the paragraphs that fit, in order: the new ones, then the ones closest to them."""
    written = [i for i, text in enumerate(paragraphs) if text.strip()]
    kept, size = [], 0
    for i in sorted(written, key=lambda i: min(abs(i - n) for n in new)):
        size += len(paragraphs[i])
        if size > MAX_NOTE_CHARS and i not in new:
            break
        kept.append(i)
    return sorted(kept)

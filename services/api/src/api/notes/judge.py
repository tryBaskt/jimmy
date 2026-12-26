"""Asks the user's model which new paragraphs need a comment in the margin, and what it should say."""

from typing import Literal

from pydantic import BaseModel

from api.notes.background import MAX_PAPERS, Background
from api.notes.comments import Edit, NewComment
from api.plugins import llm_access
from api.portfolios.answers import ask
from api.prompts import store

# With a longer note, the model only sees the paragraphs nearest to the new ones
MAX_NOTE_CHARS = 60_000


class _Edit(BaseModel):
    paragraph: int
    new_text: str


class _Verdict(BaseModel):
    paragraph: int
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
    prompt_versions: store.Versions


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
    answer = ask(model, instructions, data, _Answer)
    if wanted := background.read(answer.papers_to_read):
        answer = ask(model, instructions, data | {"papers_read": wanted}, _Answer)
    comments = {}
    for verdict in answer.verdicts:
        if verdict.paragraph - 1 in new and (comment := _comment(verdict, paragraphs)):
            comments[verdict.paragraph] = comment
    return Judgement(comments=list(comments.values()), prompt_versions=store.versions(prompt))


def _comment(verdict: _Verdict, paragraphs: list[str]) -> NewComment | None:
    if not verdict.finished or verdict.kind == "NONE":
        return None
    edits = {}
    if verdict.kind in ("MISTAKE", "CHANGE"):
        for edit in verdict.edits:
            if not 1 <= edit.paragraph <= len(paragraphs):
                continue
            old, text = paragraphs[edit.paragraph - 1], " ".join(edit.new_text.split())
            if old.strip() and text != old:
                edits[old] = Edit(old_text=old, new_text=text)
    lines = verdict.passage.splitlines() if verdict.kind == "REQUEST" else []
    passage = "\n".join(line.strip() for line in lines if line.strip())
    text = verdict.comment.strip()
    if not (text or edits or passage):
        return None
    return NewComment(
        paragraph=paragraphs[verdict.paragraph - 1],
        kind=verdict.kind,
        comment=text,
        edits=list(edits.values()),
        passage=passage or None,
    )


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

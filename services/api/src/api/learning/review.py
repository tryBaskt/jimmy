"""The daily review of one user: the model compares what's new with what Jimmy knows, and code checks and makes its changes."""

from functools import partial
from typing import Literal

from pydantic import BaseModel

from api.exchanges import Exchange
from api.learning import news, profile
from api.learning.news import News
from api.learning.profile import Finding, UserProfile
from api.plugins import llm_access
from api.portfolios.answers import ask
from api.prompts import store

# How much the model gets at a time
BATCH_CHARACTERS = 100_000
FINDING_CHARACTERS = 200

OPTIONS = {"timeout": 240, "retries": 0}


class _Change(BaseModel):
    action: Literal["ADD", "STRENGTHEN", "WEAKEN", "DROP"]
    finding_id: str
    finding: str
    evidence_ids: list[str]


class _Changes(BaseModel):
    changes: list[_Change]


def run(user_id: str) -> None:
    """Raises any of the errors in llm_access.ERRORS. Then the next review starts from the same place."""
    model = llm_access.model_for(user_id, "LEARNING")
    if not model:
        return
    found, until = news.load(user_id)
    for batch in _batches(found):
        by_id = {f"e{number}": one for number, one in enumerate(batch, 1)}
        changes = _ask(model, profile.load(user_id), by_id)
        if changes:
            profile.change(user_id, partial(_make, changes, by_id))
    news.finish(user_id, until)


def _batches(found: list[News]) -> list[list[News]]:
    batches, size = [], BATCH_CHARACTERS
    for one in found:
        length = len(str(one.data))
        if size + length > BATCH_CHARACTERS:
            batches.append([])
            size = 0
        batches[-1].append(one)
        size += length
    return batches


def _ask(model: llm_access.ResearchModel, known: UserProfile, by_id: dict[str, News]) -> list[_Change]:
    prompt = store.load("learn_about_user")
    data = {
        "findings": [
            {"id": str(f.id), "finding": f.finding, "confidence": f.confidence(), "seen_in": f.seen_in()}
            for f in known.current()
        ],
        "removed_by_the_user": [{"id": str(r.id), "finding": r.finding} for r in known.removed],
        "new": [{"id": id} | one.data for id, one in by_id.items()],
    }
    return ask(model, prompt.text, data, _Changes, Exchange("LEARNING", store.versions(prompt)), **OPTIONS).changes


def _make(changes: list[_Change], by_id: dict[str, News], current: UserProfile) -> None:
    """Leaves out changes without real evidence, or to a finding that isn't there."""
    for change in changes:
        evidence = [by_id[id].evidence for id in dict.fromkeys(change.evidence_ids) if id in by_id]
        words = " ".join(change.finding.split())[:FINDING_CHARACTERS]
        finding = next((f for f in current.findings if str(f.id) == change.finding_id), None)
        if change.action == "ADD":
            used = {key for r in current.removed if str(r.id) == change.finding_id for key in r.keys}
            evidence = [one for one in evidence if one.key not in used]
            finding = next((f for f in current.findings if f.finding.lower() == words.lower()), None)
            if evidence and words and not finding:
                finding = Finding(finding=words, evidence=[])
                current.findings.append(finding)
        if not evidence or not finding:
            continue
        if change.action == "DROP":
            current.findings.remove(finding)
            continue
        if change.action == "STRENGTHEN" and words:
            finding.finding = words
        finding.add([one.model_copy(update={"against": change.action == "WEAKEN"}) for one in evidence])

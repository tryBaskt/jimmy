"""Asks the user's model whether a research paper would interest the person behind a portfolio, given how they invest."""

from typing import Literal

from pydantic import BaseModel

from api.exchanges import Exchange
from api.plugins import llm_access
from api.portfolio_checks.checks import HIGHLIGHT_SCORE, Result
from api.portfolios.answers import ask
from api.portfolios.profiles import SavedProfile
from api.portfolios.traits import TRAITS
from api.prompts import store
from api.research_papers.quotes import MAX_QUOTES, Quote, keep_real

# Enough to show how they invest. The findings already describe the rest.
MAX_HOLDINGS = 15


class _Answer(BaseModel):
    traits: list[Literal[*TRAITS]]
    explanation: str
    score: int
    evidence: list[Quote]


def judge(model: llm_access.ResearchModel, paper: bytes, s3_key: str, pages: list[str], saved: SavedProfile) -> Result:
    """`paper` is the PDF the model reads, from `s3_key`, and `pages` is its text, to check the quotes against.

    Raises any of the errors in llm_access.ERRORS.
    """
    prompt = store.load("score_paper_to_portfolio")
    findings = {name: trait for name, trait in saved.profile.traits.items() if trait.status in ("SHOWN", "INFERRED")}
    profile = {
        "summary": saved.profile.summary,
        "findings": {
            name: {"finding": trait.finding, "confidence": trait.confidence} for name, trait in findings.items()
        },
        "holdings": [
            {"name": holding.name, "weight_pct": holding.weight_pct}
            for holding in saved.profile.holdings[:MAX_HOLDINGS]
        ],
    }
    exchange = Exchange("PORTFOLIOS", store.versions(prompt), pdf_key=s3_key)
    answer = ask(model, prompt.fill(max_quotes=MAX_QUOTES), {"profile": profile}, _Answer, exchange, pdf=paper)
    score = min(max(answer.score, 0), 100)
    traits = [name for name in dict.fromkeys(answer.traits) if name in findings] if score else []
    if not traits:  # nothing in the profile backs it up
        score = min(score, HIGHLIGHT_SCORE - 1)
    return Result(
        score=score,
        traits=traits,
        explanation=answer.explanation.strip(),
        evidence=keep_real(answer.evidence, pages) if score else [],
        profile_created_at=saved.created_at.isoformat(),
        llm_model=model.model,
        prompt_versions=store.versions(prompt),
    )

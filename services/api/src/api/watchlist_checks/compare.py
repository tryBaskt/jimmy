"""Asks the user's model how well a research paper matches one of their watchlist ideas."""

import json
from typing import Literal

from pydantic import BaseModel

from api.exchanges import Exchange
from api.plugins import llm_access
from api.prompts import store
from api.research_papers.quotes import MAX_QUOTES, Quote, keep_real
from api.watchlist_checks.checks import Result
from jimmy_common import plugins

ANSWER_FORMAT = {
    "type": "object",
    "properties": {
        "explanation": {"type": "string"},
        "match_pct": {"type": "integer"},
        "direction": {"type": "string", "enum": ["SUPPORTS", "CONTRADICTS", "MIXED", "NONE"]},
        "evidence": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"quote": {"type": "string"}, "page": {"type": "integer"}},
                "required": ["quote", "page"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["explanation", "match_pct", "direction", "evidence"],
    "additionalProperties": False,
}


class _Answer(BaseModel):
    explanation: str
    match_pct: int
    direction: Literal["SUPPORTS", "CONTRADICTS", "MIXED", "NONE"]
    evidence: list[Quote]


def compare(
    model: llm_access.ResearchModel, paper: bytes, s3_key: str, pages: list[str], idea: dict[str, str | None]
) -> Result:
    """`paper` is the PDF the model reads, from `s3_key`, and `pages` is its text, to check the quotes against.

    Raises any of the errors in llm_access.ERRORS.
    """
    prompt = store.load("score_paper_to_idea")
    question = f"<idea>\n{json.dumps(idea, ensure_ascii=False)}\n</idea>"
    instructions = prompt.fill(max_quotes=MAX_QUOTES)
    exchange = Exchange("WATCHLIST", store.versions(prompt), pdf_key=s3_key)
    text = model.ask(instructions, question, ANSWER_FORMAT, exchange, pdf=paper)
    try:
        answer = _Answer.model_validate_json(text)
    except ValueError as error:
        raise plugins.ProviderUnavailable from error

    match_pct = min(max(answer.match_pct, 0), 100)
    return Result(
        match_pct=match_pct,
        direction=None if match_pct == 0 or answer.direction == "NONE" else answer.direction,
        explanation=answer.explanation.strip(),
        evidence=keep_real(answer.evidence, pages) if match_pct else [],
        llm_model=model.model,
        prompt_versions=store.versions(prompt),
    )

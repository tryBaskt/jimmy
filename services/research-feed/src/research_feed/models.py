"""Data shapes used across the research feed pipeline."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

DocType = Literal[
    "initiation",
    "rating_change",
    "earnings_preview",
    "earnings_review",
    "company_update",
    "macro",
    "strategy",
    "thematic",
    "flash",
    "other",
]


class Company(BaseModel):
    name: str
    ticker: str | None = None


class Call(BaseModel):
    direction: Literal["positive", "negative", "neutral", "none"] = "none"
    rating: str | None = None
    price_target: str | None = None
    changed: bool = False


class Extracted(BaseModel):
    """What the extractor reads out of one research email."""

    title: str
    source: str | None = Field(default=None, description="Bank, broker or research provider")
    authors: list[str] = []
    doc_type: DocType = "other"
    summary: str = Field(description="Two sentences")
    key_points: list[str] = Field(default_factory=list, description="3-5 short points")
    companies: list[Company] = []
    industries: list[str] = []
    regions: list[str] = []
    themes: list[str] = []
    macro_topics: list[str] = []
    call: Call = Field(default_factory=Call)


class ResearchItem(BaseModel):
    id: str
    received_at: datetime
    extracted: Extracted


class Reason(BaseModel):
    text: str
    source: str = Field(description="Name of the context block the reason comes from, e.g. investor_profile")


class Matched(BaseModel):
    holdings: list[str] = []
    interests: list[str] = []


class Judgement(BaseModel):
    item_id: str
    score: int = Field(ge=0, le=100)
    reasons: list[Reason] = Field(default_factory=list, max_length=3)
    matched: Matched = Field(default_factory=Matched)


class ContextBlock(BaseModel):
    """One input to the judge, e.g. the investor profile. `fingerprint` changes whenever its inputs change."""

    name: str
    title: str
    text: str
    fingerprint: str
    holdings: list[str] = []  # symbols the judge may cite as matched holdings

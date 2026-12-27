"""The formats models answer in, besides the statement's."""

import json
from typing import Literal

from pydantic import BaseModel, ValidationError

from api.exchanges import Exchange
from api.plugins import llm_access
from api.portfolios.profiles import Confidence
from api.portfolios.statement import Account
from api.portfolios.traits import TRAITS
from jimmy_common import plugins

Region = Literal[
    "US", "CANADA", "LATIN_AMERICA", "EUROPE", "MIDDLE_EAST_AND_AFRICA", "JAPAN", "CHINA", "INDIA", "OTHER_ASIA_PACIFIC"
]
Sector = Literal[
    "ENERGY", "MATERIALS", "INDUSTRIALS", "CONSUMER_DISCRETIONARY", "CONSUMER_STAPLES", "HEALTH_CARE", "FINANCIALS",
    "TECHNOLOGY", "COMMUNICATION_SERVICES", "UTILITIES", "REAL_ESTATE",
]  # fmt: skip


class Reading(BaseModel):
    is_monthly_report: bool  # first, so that the model decides before it copies anything out
    accounts: list[Account]


class RegionShare(BaseModel):
    name: Region
    pct: int


class SectorShare(BaseModel):
    name: Sector
    pct: int


class Security(BaseModel):
    symbol: str
    known: bool
    what_it_is: str
    kind: Literal["STOCK", "ETF", "FUND", "BOND", "OPTION", "CRYPTO", "CASH", "OTHER", "UNKNOWN"]
    asset_class: Literal[
        "EQUITY", "FIXED_INCOME", "INFLATION_LINKED", "REAL_ESTATE", "COMMODITY", "CRYPTO", "PRIVATE_ASSETS", "CASH",
        "MIXED", "UNKNOWN",
    ]  # fmt: skip
    regions: list[RegionShare]
    sectors: list[SectorShare]
    company_size: Literal["LARGE", "MID", "SMALL", "MIXED", "NONE"]
    styles: list[Literal["VALUE", "GROWTH", "MOMENTUM", "QUALITY", "INCOME", "LOW_VOLATILITY", "EQUAL_WEIGHT"]]
    direction: Literal["LONG", "INVERSE", "NONE"]
    leverage: float
    currency: str
    driven_by: list[str]


class Securities(BaseModel):
    securities: list[Security]


class PlannedDecision(BaseModel):
    title: str
    what_changed: str
    change_ids: list[str]
    search: str


class Plan(BaseModel):
    decisions: list[PlannedDecision]


class PossibleReason(BaseModel):
    kind: Literal["NEWS", "PRICE_MOVE", "REBALANCING", "NEW_MONEY", "SWAP", "TAX", "VIEW_CHANGE"]
    reason: str
    evidence_ids: list[str]
    confidence: Confidence


class Explanation(BaseModel):
    reasons: list[PossibleReason]
    summary: str
    another_search: str


class WrittenTrait(BaseModel):
    trait: Literal[*TRAITS]
    status: Literal["SHOWN", "INFERRED", "NEEDS_MORE", "NOT_AVAILABLE"]
    finding: str
    evidence_ids: list[str]
    confidence: Confidence
    change: str


class WrittenProfile(BaseModel):
    summary: str
    traits: list[WrittenTrait]


def ask[Answer: BaseModel](
    model: llm_access.ResearchModel,
    instructions: str,
    data: dict,
    answer_type: type[Answer],
    exchange: Exchange,
    **options,
) -> Answer:
    """Send each piece of data in a tag with its name, and get an answer with the fields of `answer_type`."""
    text = "\n\n".join(f"<{name}>\n{json.dumps(value, ensure_ascii=False)}\n</{name}>" for name, value in data.items())
    text = text or "Here is the file."  # providers refuse an empty message
    answer_format = _strict(answer_type.model_json_schema())
    try:
        return answer_type.model_validate_json(model.ask(instructions, text, answer_format, exchange, **options))
    except ValidationError as error:
        raise plugins.ProviderUnavailable from error


def _strict(schema):
    """The way both providers want it: every field required, and no others."""
    if isinstance(schema, list):
        return [_strict(part) for part in schema]
    if not isinstance(schema, dict):
        return schema
    schema = {name: _strict(value) for name, value in schema.items() if name != "title" or not isinstance(value, str)}
    if schema.get("type") == "object":
        schema |= {"required": list(schema["properties"]), "additionalProperties": False}
    return schema

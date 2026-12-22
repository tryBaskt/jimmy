"""The portfolio profiles, in DynamoDB. Each report adds a new one, and old ones never change.

Every profile has the same format, so that a model can read the earlier ones and compare them.
"""

import json
import os
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

import boto3
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from pydantic import BaseModel

from api.portfolios.prompts import TRAITS

Confidence = Literal["HIGH", "MEDIUM", "LOW"]


class Evidence(BaseModel):
    text: str
    month: str
    page: int | None  # None if it isn't on one page, such as a calculated number


class Trait(BaseModel):
    status: Literal["SHOWN", "INFERRED", "NEEDS_MORE", "NOT_AVAILABLE"]
    finding: str
    confidence: Confidence
    evidence: list[Evidence]
    change: str | None  # what's new since the last profile


class Holding(BaseModel):
    symbol: str
    name: str
    weight_pct: float
    about: dict  # what prompts.DESCRIBE says about it


class WeightChange(BaseModel):
    symbol: str
    name: str
    before_pct: float
    after_pct: float


class Reason(BaseModel):
    kind: str
    reason: str
    confidence: Confidence


class Source(BaseModel):
    headline: str
    source: str
    date: str
    url: str | None


class Decision(BaseModel):
    title: str
    changes: list[WeightChange]
    summary: str
    reasons: list[Reason]
    sources: list[Source]


class Profile(BaseModel):
    summary: str
    traits: dict[str, Trait]  # all of prompts.TRAITS, in that order
    holdings: list[Holding]  # largest first
    numbers: dict[str, str]
    decisions: list[Decision]


class SavedProfile(BaseModel):
    portfolio_id: UUID
    created_at: datetime
    user_id: str
    report_id: UUID
    report_month: str
    months_covered: int
    prompt_version: int
    llm_model: str
    profile: Profile


def save(**fields) -> None:
    saved = SavedProfile(created_at=datetime.now(UTC), **fields)
    item = json.loads(saved.model_dump_json(), parse_float=Decimal)
    serialize = TypeSerializer().serialize
    boto3.client("dynamodb").put_item(TableName=_table(), Item={name: serialize(value) for name, value in item.items()})


def list_for_portfolio(portfolio_id: UUID) -> list[SavedProfile]:
    """The newest profile for each month, oldest month first."""
    pages = (
        boto3.client("dynamodb")
        .get_paginator("query")
        .paginate(
            TableName=_table(),
            KeyConditionExpression="portfolio_id = :id",
            ExpressionAttributeValues={":id": {"S": str(portfolio_id)}},
        )
    )
    read = TypeDeserializer().deserialize
    # Oldest first, so a later profile for the same month replaces the earlier one
    by_month = {}
    for page in pages:
        for item in page["Items"]:
            item = json.dumps({name: read(value) for name, value in item.items()}, default=_number)
            saved = SavedProfile.model_validate_json(item)
            # DynamoDB doesn't keep their order
            saved.profile.traits = {name: saved.profile.traits[name] for name in TRAITS}
            by_month[saved.report_month] = saved
    return [by_month[month] for month in sorted(by_month)]


def _number(value: Decimal) -> int | float:
    return int(value) if value == int(value) else float(value)


def _table() -> str:
    return os.environ["PORTFOLIO_PROFILES_TABLE"]

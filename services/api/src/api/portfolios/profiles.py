"""The portfolio profiles, in DynamoDB. Each upload adds a new one, and old ones never change.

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

from api.portfolios.traits import TRAITS
from api.prompts.store import Versions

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
    about: dict  # what the `describe_new_holdings` prompt says about it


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


class MonthOfProfile(BaseModel):
    month: str
    numbers: dict[str, str]
    decisions: list[Decision]


class Profile(BaseModel):
    summary: str
    traits: dict[str, Trait]  # all of prompts.TRAITS, in that order
    holdings: list[Holding]  # in the latest month, largest first
    months: list[MonthOfProfile]  # the ones in this upload, oldest first. Earlier profiles have the rest.


class SavedProfile(BaseModel):
    portfolio_id: UUID
    created_at: datetime
    user_id: str
    upload_id: UUID
    report_month: str  # the latest one
    months_covered: int
    prompt_version: int | None = None  # one number for all the prompts, only in older profiles
    prompt_versions: Versions = {}
    llm_model: str
    profile: Profile


def save(**fields) -> None:
    saved = SavedProfile(created_at=datetime.now(UTC), **fields)
    item = json.loads(saved.model_dump_json(exclude={"prompt_version"}), parse_float=Decimal)
    serialize = TypeSerializer().serialize
    boto3.client("dynamodb").put_item(TableName=_table(), Item={name: serialize(value) for name, value in item.items()})


def list_for_portfolio(portfolio_id: UUID) -> list[SavedProfile]:
    """Oldest first. The last one is the one users see."""
    pages = (
        boto3.client("dynamodb")
        .get_paginator("query")
        .paginate(
            TableName=_table(),
            KeyConditionExpression="portfolio_id = :id",
            ConsistentRead=True,  # a profile is read right after it's saved
            ExpressionAttributeValues={":id": {"S": str(portfolio_id)}},
        )
    )
    read = TypeDeserializer().deserialize
    saved = []
    for page in pages:
        for item in page["Items"]:
            item = _one_per_upload({name: read(value) for name, value in item.items()})
            profile = SavedProfile.model_validate_json(json.dumps(item, default=_number))
            # DynamoDB doesn't keep their order
            profile.profile.traits = {name: profile.profile.traits[name] for name in TRAITS}
            saved.append(profile)
    return saved


def all_months(saved: list[SavedProfile]) -> list[MonthOfProfile]:
    """Every month in the profiles, oldest first. If a month was uploaded again, the newer one counts."""
    by_month = {month.month: month for profile in saved for month in profile.profile.months}
    return [by_month[month] for month in sorted(by_month)]


def _one_per_upload(item: dict) -> dict:
    """Prompt version 1 wrote a profile for each report, with one month in it. Its upload has the report's ID."""
    if "report_id" not in item:
        return item
    profile = dict(item["profile"])
    month = {"month": item["report_month"], "numbers": profile.pop("numbers"), "decisions": profile.pop("decisions")}
    return item | {"upload_id": item["report_id"], "profile": profile | {"months": [month]}}


def _number(value: Decimal) -> int | float:
    return int(value) if value == int(value) else float(value)


def _table() -> str:
    return os.environ["PORTFOLIO_PROFILES_TABLE"]

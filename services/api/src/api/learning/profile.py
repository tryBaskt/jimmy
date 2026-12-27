"""What Jimmy knows about each user, in DynamoDB: findings in plain language, each with its evidence.

Code works out how sure a finding is, from its evidence. Old evidence counts for less, so a finding fades if nothing new
supports it.
"""

import json
import os
from collections import Counter
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Literal
from uuid import UUID, uuid4

import boto3
from botocore.exceptions import ClientError
from pydantic import BaseModel, Field

Confidence = Literal["HIGH", "MEDIUM", "LOW"]

# Evidence counts half as much after this many days
HALF_LIFE_DAYS = 180
# How much evidence each confidence needs. One new piece counts as 1, so seeing something once is never more than LOW.
NEEDS: dict[Confidence, float] = {"HIGH": 3.5, "MEDIUM": 1.5, "LOW": 0.5}

# DynamoDB keeps up to 400 KB for each user
MAX_FINDINGS = 40
MAX_REMOVED = 50
MAX_EVIDENCE = 20
TRIES = 5


class Evidence(BaseModel):
    what: str  # such as note, or opened paper
    key: str  # the same for everything that counts as one piece, such as all the passages of a note
    date: date
    text: str
    against: bool = False  # whether it speaks against the finding


class Finding(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    finding: str
    evidence: list[Evidence]

    def strength(self) -> float:
        today = datetime.now(UTC).date()
        return sum(
            (-1 if evidence.against else 1) * 0.5 ** (max((today - evidence.date).days, 0) / HALF_LIFE_DAYS)
            for evidence in self.evidence
        )

    def confidence(self) -> Confidence | None:
        """None if it has faded."""
        return next((level for level, needed in NEEDS.items() if self.strength() >= needed), None)

    def seen_in(self) -> dict[str, int]:
        """How many of each thing support it, most first, such as {"note": 6, "question": 4}."""
        return dict(Counter(evidence.what for evidence in self.evidence if not evidence.against).most_common())

    def add(self, new: list[Evidence]) -> None:
        """Keeps the newest of each piece."""
        by_key = {}
        for evidence in sorted(self.evidence + new, key=lambda evidence: evidence.date):
            by_key[evidence.key] = evidence
        self.evidence = sorted(by_key.values(), key=lambda evidence: evidence.date)[-MAX_EVIDENCE:]


class Removed(BaseModel):
    """A finding the user removed. It isn't learned again from the same evidence."""

    id: UUID
    finding: str
    keys: list[str]


class UserProfile(BaseModel):
    findings: list[Finding] = []
    removed: list[Removed] = []
    updated_at: str | None = None  # None if there's nothing saved yet

    def current(self) -> list[Finding]:
        """The findings that haven't faded, surest first."""
        return sorted((f for f in self.findings if f.confidence()), key=lambda f: f.strength(), reverse=True)


def load(user_id: str) -> UserProfile:
    items = boto3.client("dynamodb").query(
        TableName=os.environ["USER_PROFILES_TABLE"],
        KeyConditionExpression="user_id = :id",
        ExpressionAttributeValues={":id": {"S": user_id}},
        ConsistentRead=True,
    )["Items"]
    if not items:
        return UserProfile()
    return UserProfile(**json.loads(items[0]["profile"]["S"]), updated_at=items[0]["updated_at"]["S"])


def change(user_id: str, make_changes: Callable[[UserProfile], None]) -> None:
    """The user can remove a finding while a review is running. Then the changes are made again, to the newer profile."""
    for _ in range(TRIES):
        profile = load(user_id)
        make_changes(profile)
        profile.findings = profile.current()[:MAX_FINDINGS]
        profile.removed = profile.removed[-MAX_REMOVED:]
        if _save(user_id, profile):
            return
    raise RuntimeError("The profile kept changing")


def remove(user_id: str, finding_id: UUID) -> bool:
    """False if there's no such finding."""
    found = False

    def take_out(profile: UserProfile) -> None:
        nonlocal found
        finding = next((f for f in profile.findings if f.id == finding_id), None)
        found = finding is not None
        if finding:
            profile.findings.remove(finding)
            keys = [evidence.key for evidence in finding.evidence]
            profile.removed.append(Removed(id=finding.id, finding=finding.finding, keys=keys))

    change(user_id, take_out)
    return found


def _save(user_id: str, profile: UserProfile) -> bool:
    """False if it changed since it was loaded."""
    item = {
        "user_id": {"S": user_id},
        "profile": {"S": profile.model_dump_json(exclude={"updated_at"})},
        "updated_at": {"S": datetime.now(UTC).isoformat()},
    }
    if profile.updated_at:
        condition = {
            "ConditionExpression": "updated_at = :loaded",
            "ExpressionAttributeValues": {":loaded": {"S": profile.updated_at}},
        }
    else:
        condition = {"ConditionExpression": "attribute_not_exists(user_id)"}
    try:
        boto3.client("dynamodb").put_item(TableName=os.environ["USER_PROFILES_TABLE"], Item=item, **condition)
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise
    return True

"""What Jimmy knows about the user, which they can see, and remove findings from."""

from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api.learning import profile
from jimmy_common.service import UserId

router = APIRouter(prefix="/user-profile/findings")


class SeenIn(BaseModel):
    what: str  # such as note, or opened paper
    count: int


class Finding(BaseModel):
    id: UUID
    finding: str
    seen_in: list[SeenIn]


@router.get("")
def list_findings(user_id: UserId) -> list[Finding]:
    """Surest first."""
    return [
        Finding(id=f.id, finding=f.finding, seen_in=[SeenIn(what=w, count=c) for w, c in f.seen_in().items()])
        for f in profile.load(user_id).current()
    ]


@router.delete("/{finding_id}", status_code=204)
def remove_finding(finding_id: UUID, user_id: UserId) -> None:
    if not profile.remove(user_id, finding_id):
        raise HTTPException(404, "No such finding")

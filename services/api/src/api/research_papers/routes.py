"""The research papers users upload, and how well each one matches their watchlist."""

import hashlib
from datetime import datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, StringConstraints

from api import kimi
from api.research_papers import paper_check, pdf, storage
from api.watchlist_checks import checks, worker
from jimmy_common import db
from jimmy_common.service import UserId

router = APIRouter(prefix="/research-papers")

# A paper shows the ideas it matches by at least this much
GOOD_MATCH_PCT = 50


class UploadLink(BaseModel):
    upload_id: UUID
    url: str
    fields: dict[str, str]  # sent to the address along with the file


class NewPaper(BaseModel):
    upload_id: UUID
    file_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255, pattern=r"^[^\x00]+$")
    ]


class CheckCounts(BaseModel):
    pending: int
    done: int
    failed: int


class Match(BaseModel):
    idea_name: str
    match_pct: int


class Paper(BaseModel):
    id: UUID
    file_name: str
    created_at: datetime
    checks: CheckCounts
    matches: list[Match]  # best first


@router.post("/upload-link")
def create_upload_link(user_id: UserId) -> UploadLink:
    upload_id = uuid4()
    return UploadLink(upload_id=upload_id, **storage.create_upload_link(user_id, upload_id))


@router.post("", status_code=201)
def add_paper(body: NewPaper, user_id: UserId) -> Paper:
    """Check that the upload is a research paper, then save it and start checking it against the watchlist."""
    try:
        file = storage.read_upload(user_id, body.upload_id)
    except storage.UploadNotFound:
        raise HTTPException(404, "No such upload")
    try:
        file_hash = hashlib.sha256(file).hexdigest()
        with db.connect() as conn:
            if conn.execute(
                "SELECT 1 FROM research_papers WHERE user_id = %s AND file_hash = %s", (user_id, file_hash)
            ).fetchone():
                raise HTTPException(409, "The user already has this paper")
        pages = pdf.read_pages(file)
        paper_check.check_paper(body.file_name, pages)
        paper_id = _save(user_id, body.file_name, file, file_hash, pages)
    except (pdf.Unreadable, paper_check.NotResearch) as refusal:
        raise HTTPException(400, str(refusal))
    except kimi.KimiUnavailable:
        raise HTTPException(502, "Couldn't check the paper")
    except UniqueViolation:  # the same file, added twice at the same moment
        raise HTTPException(409, "The user already has this paper")
    finally:
        storage.delete_upload(user_id, body.upload_id)
    worker.wake()
    return _papers(user_id, paper_id)[0]


@router.get("")
def list_papers(user_id: UserId) -> list[Paper]:
    return _papers(user_id)


@router.get("/{paper_id}/checks")
def list_checks(paper_id: UUID, user_id: UserId) -> list[checks.Check]:
    """How well the paper matches each idea on the user's watchlist, best match first."""
    with db.connect() as conn:
        if not conn.execute(
            "SELECT 1 FROM research_papers WHERE id = %s AND user_id = %s", (paper_id, user_id)
        ).fetchone():
            raise HTTPException(404, "No such paper")
        return checks.list_for_paper(conn, paper_id)


def _save(user_id: str, file_name: str, file: bytes, file_hash: str, pages: list[str]) -> UUID:
    key = storage.save_paper(user_id, file, pages)
    try:
        with db.connect() as conn:
            checks.lock_user(conn, user_id)
            paper_id = conn.execute(
                "INSERT INTO research_papers (user_id, file_name, s3_key, file_hash) VALUES (%s, %s, %s, %s) RETURNING id",
                (user_id, file_name, key, file_hash),
            ).fetchone()["id"]
            checks.add_for_paper(conn, user_id, paper_id)
            return paper_id
    except Exception:
        storage.delete_paper(key)
        raise


def _papers(user_id: str, paper_id: UUID | None = None) -> list[Paper]:
    """The user's papers, newest first, or only the one asked for."""
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT p.id, p.file_name, p.created_at,
                   json_build_object(
                       'pending', count(*) FILTER (WHERE c.status = 'PENDING'),
                       'done', count(*) FILTER (WHERE c.status = 'DONE'),
                       'failed', count(*) FILTER (WHERE c.status = 'FAILED')
                   ) AS checks,
                   coalesce(
                       json_agg(json_build_object('idea_name', w.name, 'match_pct', c.match_pct)
                                ORDER BY c.match_pct DESC, w.name)
                           FILTER (WHERE c.match_pct >= %(good_match)s),
                       '[]'
                   ) AS matches
            FROM research_papers p
            LEFT JOIN watchlist_check c ON c.research_paper_id = p.id AND c.status <> 'WATCHLIST_DELETED'
            LEFT JOIN research_watchlist w ON w.id = c.watchlist_id
            WHERE p.user_id = %(user_id)s AND (%(paper_id)s::uuid IS NULL OR p.id = %(paper_id)s)
            GROUP BY p.id
            ORDER BY p.created_at DESC
            """,
            {"good_match": GOOD_MATCH_PCT, "user_id": user_id, "paper_id": paper_id},
        ).fetchall()
    return [Paper(**row) for row in rows]

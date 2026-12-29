"""The research papers users upload, and how well each one fits their portfolios and watchlist."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints

from api import events, kimi, pdf
from api.email_accounts import google
from api.email_scans import scans
from api.portfolio_checks import checks as portfolio_checks
from api.prompts import store
from api.research_papers import intake, paper_check, storage
from api.search import worker as search
from api.watchlist_checks import checks, worker
from jimmy_common import db
from jimmy_common.service import UserId

router = APIRouter(prefix="/research-papers")

# A paper shows the ideas it matches by at least this much
GOOD_MATCH_PCT = 50

COMPARE_SECONDS = 10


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


class Fit(BaseModel):
    portfolio_name: str
    score: int


class Match(BaseModel):
    idea_name: str
    match_pct: int


class Paper(BaseModel):
    id: UUID
    file_name: str
    research_paper_name: str | None  # empty for papers from before names were saved
    created_at: datetime
    checks: CheckCounts
    portfolios: list[Fit]  # the ones it would interest, best fit first
    matches: list[Match]  # best first


class CheckResults(BaseModel):
    portfolios: list[portfolio_checks.Check]
    ideas: list[checks.Check]


class Source(BaseModel):
    type: Literal["EMAIL", "UPLOAD"]
    url: str  # opens the email, or downloads the PDF
    pdf_url: str  # shows the PDF in the browser


@router.post("/upload-link")
def create_upload_link(user_id: UserId) -> UploadLink:
    upload_id = uuid4()
    return UploadLink(upload_id=upload_id, **storage.create_upload_link(user_id, upload_id))


@router.post("", status_code=201)
def add_paper(body: NewPaper, user_id: UserId) -> Paper:
    """Check that the upload is a research paper the user doesn't have, then save it and start checking it against the
    portfolios and watchlist."""
    try:
        file = storage.read_upload(user_id, body.upload_id)
    except storage.UploadNotFound:
        raise HTTPException(404, "No such upload")
    try:
        # The gateway gives up after 24 seconds, so there's only time for one quick try at comparing it with others
        paper_id, _ = intake.add(user_id, body.file_name, file, timeout=COMPARE_SECONDS, retries=0)
    except intake.Duplicate:
        raise HTTPException(409, "The user already has this paper")
    except (pdf.Unreadable, paper_check.NotResearch) as refusal:
        raise HTTPException(400, str(refusal))
    except kimi.KimiUnavailable, store.PromptUnavailable:
        raise HTTPException(502, "Couldn't check the paper")
    finally:
        storage.delete_upload(user_id, body.upload_id)
    with db.connect() as conn:
        events.save(conn, user_id, "PAPER_UPLOADED", paper_id)
    worker.send_waiting()
    search.send_waiting()
    return _papers(user_id, paper_id)[0]


@router.get("")
def list_papers(user_id: UserId) -> list[Paper]:
    return _papers(user_id)


@router.get("/{paper_id}/checks")
def list_checks(paper_id: UUID, user_id: UserId) -> CheckResults:
    """How well the paper fits each of the user's portfolios and watchlist ideas, best first."""
    with db.connect() as conn:
        if not conn.execute(
            "SELECT 1 FROM research_papers WHERE id = %s AND user_id = %s", (paper_id, user_id)
        ).fetchone():
            raise HTTPException(404, "No such paper")
        return CheckResults(
            portfolios=portfolio_checks.list_for_paper(conn, paper_id), ideas=checks.list_for_paper(conn, paper_id)
        )


@router.get("/{paper_id}/source")
def get_source(paper_id: UUID, user_id: UserId) -> Source:
    """A link that shows the PDF, and one to the email it came from, or to download it if the user uploaded it."""
    with db.connect() as conn:
        paper = conn.execute(
            "SELECT file_name, s3_key FROM research_papers WHERE id = %s AND user_id = %s", (paper_id, user_id)
        ).fetchone()
        if not paper:
            raise HTTPException(404, "No such paper")
        email = scans.find_email(conn, paper_id)
    pdf_url = storage.create_view_link(paper["s3_key"])
    if email:
        return Source(type="EMAIL", url=google.link_to_email(email["email"], email["message_id"]), pdf_url=pdf_url)
    download_url = storage.create_download_link(paper["s3_key"], paper["file_name"])
    return Source(type="UPLOAD", url=download_url, pdf_url=pdf_url)


def _papers(user_id: str, paper_id: UUID | None = None) -> list[Paper]:
    """The user's papers, newest first, or only the one asked for."""
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT p.id, p.file_name, p.research_paper_name, p.created_at,
                   json_build_object(
                       'pending', count(*) FILTER (WHERE c.status = 'PENDING'),
                       'done', count(*) FILTER (WHERE c.status = 'DONE'),
                       'failed', count(*) FILTER (WHERE c.status = 'FAILED')
                   ) AS checks,
                   (
                       SELECT coalesce(json_agg(json_build_object('portfolio_name', f.name, 'score', pc.score)
                                                ORDER BY pc.score DESC, f.name), '[]')
                       FROM portfolio_checks pc JOIN portfolios f ON f.id = pc.portfolio_id
                       WHERE pc.research_paper_id = p.id AND pc.score >= %(highlight)s
                   ) AS portfolios,
                   (
                       SELECT coalesce(json_agg(json_build_object('idea_name', w.name, 'match_pct', wc.match_pct)
                                                ORDER BY wc.match_pct DESC, w.name), '[]')
                       FROM watchlist_check wc JOIN research_watchlist w ON w.id = wc.watchlist_id
                       WHERE wc.research_paper_id = p.id AND wc.status <> 'WATCHLIST_DELETED'
                         AND wc.match_pct >= %(good_match)s
                   ) AS matches
            FROM research_papers p
            LEFT JOIN (
                SELECT research_paper_id, status FROM watchlist_check
                UNION ALL SELECT research_paper_id, status FROM portfolio_checks
            ) c ON c.research_paper_id = p.id
            WHERE p.user_id = %(user_id)s AND (%(paper_id)s::uuid IS NULL OR p.id = %(paper_id)s)
            GROUP BY p.id
            ORDER BY p.created_at DESC
            """,
            {
                "good_match": GOOD_MATCH_PCT,
                "highlight": portfolio_checks.HIGHLIGHT_SCORE,
                "user_id": user_id,
                "paper_id": paper_id,
            },
        ).fetchall()
    return [Paper(**row) for row in rows]

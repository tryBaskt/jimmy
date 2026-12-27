"""The user's portfolios, and the monthly statements they upload to each one."""

import hashlib
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field, StringConstraints

from api import events, pdf, uploads
from api.plugins import llm_access
from api.portfolios import profiles, reports, statement, storage, worker
from jimmy_common import db
from jimmy_common.service import UserId

router = APIRouter(prefix="/portfolios")

# Checking more than this could take longer than the 29 seconds a request can last
MAX_FILES = 24


class NewPortfolio(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60, pattern=r"^[^\x00]+$")]


class Portfolio(BaseModel):
    id: UUID
    name: str
    latest_month: str | None  # such as 2026-10


class UploadLink(BaseModel):
    upload_id: UUID
    url: str
    fields: dict[str, str]  # sent to the address along with the file


class UploadedFile(BaseModel):
    file_id: UUID  # the upload link's upload_id
    file_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255, pattern=r"^[^\x00]+$")
    ]


class NewUpload(BaseModel):
    files: Annotated[list[UploadedFile], Field(min_length=1, max_length=MAX_FILES)]


class Refusal(BaseModel):
    file_name: str
    reason: str


class UploadResult(BaseModel):
    refused: list[Refusal]


class Report(BaseModel):
    id: UUID
    file_name: str
    url: str
    report_month: str | None
    status: Literal["PENDING", "DONE", "FAILED"]
    problem: str | None
    # The profile is written once for the whole upload
    upload_id: UUID
    upload_status: Literal["PENDING", "DONE", "FAILED"]
    upload_problem: str | None


class MonthOfDecisions(BaseModel):
    month: str
    decisions: list[profiles.Decision]


class LatestProfile(BaseModel):
    month: str
    summary: str
    traits: dict[str, profiles.Trait]


class PortfolioDetails(BaseModel):
    id: UUID
    name: str
    profile: LatestProfile | None
    decisions: list[MonthOfDecisions]  # newest month first
    reports: list[Report]  # newest month first


@router.get("")
def list_portfolios(user_id: UserId) -> list[Portfolio]:
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT p.id, p.name, max(r.report_month) FILTER (WHERE r.status <> 'FAILED') AS latest_month
            FROM portfolios p LEFT JOIN portfolio_reports r ON r.portfolio_id = p.id
            WHERE p.user_id = %s GROUP BY p.id ORDER BY p.created_at
            """,
            (user_id,),
        ).fetchall()


@router.post("", status_code=201)
def create_portfolio(body: NewPortfolio, user_id: UserId) -> Portfolio:
    try:
        with db.connect() as conn:
            portfolio = conn.execute(
                "INSERT INTO portfolios (user_id, name) VALUES (%s, %s) RETURNING id, name, NULL AS latest_month",
                (user_id, body.name),
            ).fetchone()
            events.save(conn, user_id, "PORTFOLIO_CREATED", portfolio["id"])
            return portfolio
    except UniqueViolation:
        raise HTTPException(409, "The user already has a portfolio with this name")


@router.get("/{portfolio_id}")
def get_portfolio(portfolio_id: UUID, user_id: UserId) -> PortfolioDetails:
    portfolio = _find(portfolio_id, user_id)
    with db.connect() as conn:
        rows = reports.list_for_portfolio(conn, portfolio_id)
    saved = profiles.list_for_portfolio(portfolio_id)
    latest = saved[-1] if saved else None
    return PortfolioDetails(
        **portfolio,
        profile=latest
        and LatestProfile(month=latest.report_month, summary=latest.profile.summary, traits=latest.profile.traits),
        decisions=[
            MonthOfDecisions(month=m.month, decisions=m.decisions) for m in reversed(profiles.all_months(saved))
        ],
        reports=[Report(**row, url=storage.link_to(row["s3_key"])) for row in rows],
    )


@router.post("/{portfolio_id}/reports/upload-link")
def create_upload_link(portfolio_id: UUID, user_id: UserId) -> UploadLink:
    _find(portfolio_id, user_id)
    if not llm_access.model_name_for(user_id, "PORTFOLIO_PROFILES"):
        raise HTTPException(409, "The user has no Anthropic or OpenAI key")
    upload_id = uuid4()
    return UploadLink(upload_id=upload_id, **storage.create_upload_link(user_id, upload_id))


@router.post("/{portfolio_id}/uploads")
def add_upload(portfolio_id: UUID, body: NewUpload, user_id: UserId) -> UploadResult:
    """Save the statements as one upload, and put them on the queue to be read. Refused files are left out."""
    _find(portfolio_id, user_id)
    refused, saved = [], []
    for uploaded in body.files:
        try:
            saved.append((uploaded.file_name, *_save(portfolio_id, uploaded.file_id, user_id)))
        except pdf.Unreadable as refusal:
            refused.append(Refusal(file_name=uploaded.file_name, reason=str(refusal)))
        except uploads.UploadNotFound:
            refused.append(Refusal(file_name=uploaded.file_name, reason="It didn't upload. Try again."))

    with db.connect() as conn:
        upload_id = reports.create_upload(conn, portfolio_id)
        added = 0
        for file_name, *report in saved:
            if reports.add(conn, portfolio_id, upload_id, file_name, *report):
                added += 1
            else:
                refused.append(Refusal(file_name=file_name, reason="You already added it."))
        if added:
            events.save(conn, user_id, "STATEMENTS_UPLOADED", portfolio_id, upload_id=str(upload_id))
        else:
            conn.rollback()
    worker.send_waiting()
    return UploadResult(refused=refused)


def _save(portfolio_id: UUID, file_id: UUID, user_id: str) -> tuple[str, str, str | None]:
    """Returns the file's key in S3, its hash, and its month."""
    file = storage.read_upload(user_id, file_id)
    try:
        month = statement.find_month(pdf.read_pages(file))
        file_hash = hashlib.sha256(file).hexdigest()
        return storage.save_report(portfolio_id, file_hash, file), file_hash, month
    finally:
        storage.delete_upload(user_id, file_id)


def _find(portfolio_id: UUID, user_id: str) -> dict:
    with db.connect() as conn:
        portfolio = conn.execute(
            "SELECT id, name FROM portfolios WHERE id = %s AND user_id = %s", (portfolio_id, user_id)
        ).fetchone()
    if not portfolio:
        raise HTTPException(404, "No such portfolio")
    return portfolio

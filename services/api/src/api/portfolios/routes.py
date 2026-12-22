"""The user's portfolios, and the monthly statements they upload to each one."""

import hashlib
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, StringConstraints

from api import pdf, uploads
from api.plugins import llm_access
from api.portfolios import profiles, reports, statement, storage, worker
from jimmy_common import db
from jimmy_common.service import UserId

router = APIRouter(prefix="/portfolios")

# The user may be adding several months, and the oldest one has to be read first
WAIT_FOR_MORE_SECONDS = 30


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


class NewReport(BaseModel):
    upload_id: UUID
    file_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255, pattern=r"^[^\x00]+$")
    ]


class Report(BaseModel):
    id: UUID
    file_name: str
    url: str
    report_month: str | None
    status: Literal["PENDING", "DONE", "FAILED"]
    problem: str | None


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
            return conn.execute(
                "INSERT INTO portfolios (user_id, name) VALUES (%s, %s) RETURNING id, name, NULL AS latest_month",
                (user_id, body.name),
            ).fetchone()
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
        decisions=[MonthOfDecisions(month=p.report_month, decisions=p.profile.decisions) for p in reversed(saved)],
        reports=[Report(**row, url=storage.link_to(row["s3_key"])) for row in rows],
    )


@router.post("/{portfolio_id}/reports/upload-link")
def create_upload_link(portfolio_id: UUID, user_id: UserId) -> UploadLink:
    _find(portfolio_id, user_id)
    if not llm_access.has_research_key(user_id):
        raise HTTPException(409, "The user has no Anthropic or OpenAI key")
    upload_id = uuid4()
    return UploadLink(upload_id=upload_id, **storage.create_upload_link(user_id, upload_id))


@router.post("/{portfolio_id}/reports", status_code=204)
def add_report(portfolio_id: UUID, body: NewReport, user_id: UserId) -> None:
    """Save the statement and put it on the queue to be read."""
    _find(portfolio_id, user_id)
    try:
        file = storage.read_upload(user_id, body.upload_id)
    except uploads.UploadNotFound:
        raise HTTPException(404, "No such upload")
    try:
        month = statement.find_month(pdf.read_pages(file))
        file_hash = hashlib.sha256(file).hexdigest()
        key = storage.save_report(portfolio_id, file_hash, file)
    except pdf.Unreadable as refusal:
        raise HTTPException(400, str(refusal))
    finally:
        storage.delete_upload(user_id, body.upload_id)
    with db.connect() as conn:
        if not reports.add(conn, portfolio_id, body.file_name, key, file_hash, month):
            raise HTTPException(409, "The portfolio already has this file")
    worker.send_waiting(WAIT_FOR_MORE_SECONDS)


def _find(portfolio_id: UUID, user_id: str) -> dict:
    with db.connect() as conn:
        portfolio = conn.execute(
            "SELECT id, name FROM portfolios WHERE id = %s AND user_id = %s", (portfolio_id, user_id)
        ).fetchone()
    if not portfolio:
        raise HTTPException(404, "No such portfolio")
    return portfolio

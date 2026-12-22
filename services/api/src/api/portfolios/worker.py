"""Reads the statements and writes the profiles. The API puts a portfolio on a queue when it gets a new statement, and a
Lambda reads its oldest one, then puts the portfolio back on the queue if there are more."""

import logging
import os
from uuid import UUID

from api import sqs
from api.plugins import llm_access
from api.portfolios import profiles, prompts, reports, storage
from jimmy_common import db, plugins

log = logging.getLogger(__name__)


class NotStatement(Exception):
    """The file isn't a statement of an investment account."""


# What users see when a report can't be read
ERRORS = llm_access.ERRORS | {
    llm_access.NoKey: "You don't have an Anthropic or OpenAI key saved.",
    NotStatement: "This isn't a brokerage statement.",
}
UNEXPECTED = "Something went wrong."


def send_waiting(delay_seconds: int = 0) -> None:
    """Call this after adding a report. Sends any that aren't on the queue yet, including ones missed earlier."""
    try:
        with db.connect() as conn:
            messages = [({"portfolio_id": str(p["id"])}, p["user_id"]) for p in reports.mark_sent(conn)]
            sqs.send(os.environ["PORTFOLIO_REPORTS_QUEUE_URL"], messages, delay_seconds)
    except Exception:
        # The report is already saved, and it's sent the next time
        log.exception("Could not send the waiting portfolio reports")


def handler(event: dict, _context) -> dict:
    """The Lambda."""
    return sqs.receive(
        event,
        os.environ["PORTFOLIO_REPORTS_QUEUE_URL"],
        lambda message, tries: run(UUID(message["portfolio_id"]), tries),
    )


def run(portfolio_id: UUID, tries: int = 1) -> None:
    with db.connect() as conn:
        if tries > sqs.MAX_TRIES:
            report = {"id": reports.find_cut_off(conn, portfolio_id)}
        else:
            report = reports.claim_next(conn, portfolio_id)
    if not report or not report["id"]:  # nothing left, or already running, and then it sends the next one itself
        return
    month, problem, status = None, None, "DONE"
    try:
        if tries > sqs.MAX_TRIES:
            raise RuntimeError("Cut off every time")
        month, problem = _read(portfolio_id, report)
    except llm_access.TEMPORARY as error:
        if tries < sqs.MAX_TRIES:
            with db.connect() as conn:
                reports.release(conn, report["id"])
            raise sqs.TryAgain from error
        status, problem = "FAILED", ERRORS[type(error)]
    except tuple(ERRORS) as error:
        status, problem = "FAILED", ERRORS[type(error)]
    except Exception:
        log.exception("Portfolio report %s failed", report["id"])
        status, problem = "FAILED", UNEXPECTED
    with db.connect() as conn:
        reports.finish(conn, portfolio_id, report["id"], status, month, problem)
    send_waiting()


def _read(portfolio_id: UUID, report: dict) -> tuple[str, str | None]:
    """Write the profile. Returns the statement's month, and what didn't add up, if anything."""
    from api.portfolios import workflow  # slow to load, and the API doesn't need it

    user_id = report["user_id"]
    model = llm_access.research_model(user_id)
    if not model:
        raise llm_access.NoKey
    try:
        news_key = llm_access.key_for(user_id, "bigdata")
    except llm_access.NoKey, plugins.KeyRejected:
        news_key = None
    result = workflow.run(
        model=model,
        news_key=news_key,
        file=storage.read_report(report["s3_key"]),
        history=profiles.list_for_portfolio(portfolio_id),
    )
    if not result:
        raise NotStatement
    profiles.save(
        portfolio_id=portfolio_id,
        user_id=user_id,
        report_id=report["id"],
        report_month=result.month,
        months_covered=result.months_covered,
        prompt_version=prompts.PROMPT_VERSION,
        llm_model=model.model,
        profile=result.profile,
    )
    return result.month, f"Doesn't add up: {', and '.join(result.problems)}." if result.problems else None

"""The slow work, in a Lambda that takes one message at a time from a queue. There are two kinds:

- `report_id`: read one statement. An upload's statements are read side by side.
- `portfolio_id`: write the profile for an upload whose statements have all been read.
"""

import logging
import os
from collections.abc import Callable
from uuid import UUID

from api import sqs
from api.plugins import llm_access
from api.portfolio_checks import checks as portfolio_checks
from api.portfolios import profiles, reports, storage
from api.portfolios.statement import Statement, find_problems, month_of
from api.prompts.store import Versions
from api.search import items
from api.search import worker as search
from api.watchlist_checks import checks as watchlist_checks
from api.watchlist_checks import worker as paper_checks
from jimmy_common import db, plugins

log = logging.getLogger(__name__)


class NotMonthlyReport(Exception):
    """The file is something else, so it's skipped."""


class NothingRead(Exception):
    """None of the upload's statements could be read."""


# What users see when something fails
ERRORS = llm_access.ERRORS | {
    llm_access.NoKey: "You don't have an Anthropic or OpenAI key saved.",
    NotMonthlyReport: "Skipped, because it isn't a monthly report.",
    NothingRead: "None of the statements could be read.",
}
UNEXPECTED = "Something went wrong."


def send_waiting() -> None:
    """Call this after any change to the uploads or reports. Sends all the work that is ready and isn't on the queue
    yet, including any missed earlier."""
    try:
        with db.connect() as conn:
            sqs.send(os.environ["PORTFOLIO_REPORTS_QUEUE_URL"], reports.mark_sent(conn))
    except Exception:
        # It's all saved in the tables, and it's sent the next time
        log.exception("Could not send the waiting portfolio work")


def handler(event: dict, _context) -> dict:
    """The Lambda."""

    def work(message: dict, tries: int) -> None:
        if "report_id" in message:
            read_report(UUID(message["report_id"]), tries)
        else:
            write_profile(UUID(message["portfolio_id"]), tries)

    return sqs.receive(event, os.environ["PORTFOLIO_REPORTS_QUEUE_URL"], work)


def read_report(report_id: UUID, tries: int = 1) -> None:
    with db.connect() as conn:
        report = reports.claim_report(conn, report_id)
    if not report:
        return

    def release():
        with db.connect() as conn:
            reports.release_report(conn, report_id)

    prompt_versions: Versions = {}
    found, problem = _try(lambda: _read(report, prompt_versions), tries, release)
    with db.connect() as conn:
        if found:
            problems = find_problems(found)
            problem = f"Doesn't add up: {', and '.join(problems)}." if problems else None
            reports.finish_report(conn, report_id, "DONE", month_of(found), problem, prompt_versions)
        else:
            reports.finish_report(conn, report_id, "FAILED", None, problem, prompt_versions)
    send_waiting()


def _read(report: dict, prompt_versions: Versions) -> Statement:
    """Fills `prompt_versions` with the prompts it used, also when the file is refused."""
    from api.portfolios import reading  # slow to load, and the API doesn't need it

    result = reading.run(_model(report["user_id"]), storage.read_report(report["s3_key"]), report["s3_key"])
    prompt_versions |= result.prompt_versions
    if not result.statement:
        raise NotMonthlyReport
    storage.save_reading(report["id"], result.statement.model_dump_json())
    return result.statement


def write_profile(portfolio_id: UUID, tries: int = 1) -> None:
    with db.connect() as conn:
        find = reports.find_cut_off_upload if tries > sqs.MAX_TRIES else reports.claim_upload
        upload = find(conn, portfolio_id)
        report_ids = reports.list_read(conn, upload["id"]) if upload else []
    if not upload:  # already written, or another Lambda is writing one, and then it sends the next one itself
        return

    def release():
        with db.connect() as conn:
            reports.release_upload(conn, upload["id"])

    # An earlier try can save the profile and then stop before the upload is marked as done
    if any(profile.upload_id == upload["id"] for profile in profiles.list_for_portfolio(portfolio_id)):
        problem = None
    else:
        _, problem = _try(lambda: _write(portfolio_id, upload, report_ids), tries, release)
    with db.connect() as conn:
        watchlist_checks.lock_user(conn, upload["user_id"])
        reports.finish_upload(conn, portfolio_id, upload["id"], problem)
        if not problem:
            portfolio_checks.add_for_new_profile(conn, portfolio_id)
            items.save(conn, upload["user_id"], "PORTFOLIO", portfolio_id)
    for report_id in report_ids:
        storage.delete_reading(report_id)
    paper_checks.send_waiting()
    search.send_waiting()
    send_waiting()


def _write(portfolio_id: UUID, upload: dict, report_ids: list[UUID]) -> None:
    from api.portfolios import workflow

    if not report_ids:
        raise NothingRead
    user_id = upload["user_id"]
    model = _model(user_id)
    try:
        news_key = llm_access.key_for(user_id, "bigdata")
    except llm_access.NoKey, plugins.KeyRejected:
        news_key = None
    result = workflow.run(
        model=model,
        news_key=news_key,
        statements=[Statement.model_validate_json(storage.read_reading(report_id)) for report_id in report_ids],
        saved=profiles.list_for_portfolio(portfolio_id),
    )
    profiles.save(
        portfolio_id=portfolio_id,
        user_id=user_id,
        upload_id=upload["id"],
        report_month=result.month,
        months_covered=result.months_covered,
        prompt_versions=result.prompt_versions,
        llm_model=model.model,
        profile=result.profile,
    )


def _model(user_id: str) -> llm_access.ResearchModel:
    model = llm_access.model_for(user_id, "PORTFOLIO_PROFILES")
    if not model:
        raise llm_access.NoKey
    return model


def _try[Result](
    work: Callable[[], Result], tries: int, release: Callable[[], None]
) -> tuple[Result | None, str | None]:
    """Returns what `work` does, and what to tell the user if it failed. Raises sqs.TryAgain if it's worth another try."""
    if tries > sqs.MAX_TRIES:
        log.error("A Lambda was cut off every time")
        return None, UNEXPECTED
    try:
        return work(), None
    except llm_access.TEMPORARY as error:
        if tries < sqs.MAX_TRIES:
            release()
            raise sqs.TryAgain from error
        return None, ERRORS[type(error)]
    except tuple(ERRORS) as error:
        return None, ERRORS[type(error)]
    except Exception:
        log.exception("Portfolio work failed")
        return None, UNEXPECTED

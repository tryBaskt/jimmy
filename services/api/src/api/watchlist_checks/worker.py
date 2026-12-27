"""Runs the checks of papers against watchlist ideas, and against portfolios. Each PENDING check is put on a queue, and a
Lambda runs them, one each."""

import logging
import os
from collections.abc import Callable
from types import ModuleType
from uuid import UUID

from pydantic import BaseModel

from api import pdf, sqs
from api.plugins import llm_access
from api.portfolio_checks import checks as portfolio_checks
from api.portfolio_checks.interest import judge
from api.portfolios import profiles
from api.research_papers import storage
from api.watchlist_checks import checks
from api.watchlist_checks.compare import compare
from jimmy_common import db, plugins

log = logging.getLogger(__name__)

# What users see when a check fails
ERRORS = llm_access.ERRORS | {
    llm_access.NoKey: "Your key for this idea's model was removed.",
    plugins.ModelUnavailable: "Your key can't use this idea's model anymore.",
}
PORTFOLIO_ERRORS = llm_access.ERRORS | {llm_access.NoKey: "You don't have an Anthropic or OpenAI key saved."}
UNEXPECTED = "Something went wrong."


def send_waiting() -> None:
    """Call this after adding checks. Sends any that aren't on the queue yet, including ones missed earlier."""
    try:
        with db.connect() as conn:
            messages = [({"watchlist_check_id": str(c["id"])}, c["user_id"]) for c in checks.mark_sent(conn)]
            messages += [({"portfolio_check_id": str(c["id"])}, c["user_id"]) for c in portfolio_checks.mark_sent(conn)]
            sqs.send(os.environ["WATCHLIST_CHECKS_QUEUE_URL"], messages)
    except Exception:
        # What the user added is already saved, and these are sent the next time
        log.exception("Could not send the waiting checks")


def handler(event: dict, _context) -> dict:
    """The Lambda."""

    def work(message: dict, tries: int) -> None:
        if "portfolio_check_id" in message:
            run_portfolio_check(UUID(message["portfolio_check_id"]), tries)
        else:
            run(UUID(message["watchlist_check_id"]), tries)

    return sqs.receive(event, os.environ["WATCHLIST_CHECKS_QUEUE_URL"], work)


def run(check_id: UUID, tries: int = 1) -> None:
    _run(checks, _compare, ERRORS, check_id, tries)


def run_portfolio_check(check_id: UUID, tries: int = 1) -> None:
    _run(portfolio_checks, _judge, PORTFOLIO_ERRORS, check_id, tries)


def _run(table: ModuleType, ask: Callable[[dict], BaseModel], errors: dict, check_id: UUID, tries: int) -> None:
    """`table` is either checks.py, which have the same functions."""
    with db.connect() as conn:
        if tries > sqs.MAX_TRIES:
            table.save_failure(conn, check_id, UNEXPECTED)
            return
        check = table.claim(conn, check_id)
    if not check:  # done, removed, or already running from a second copy of the message
        return
    try:
        result = ask(check)
    except llm_access.TEMPORARY as error:
        if tries < sqs.MAX_TRIES:
            with db.connect() as conn:
                table.release(conn, check_id)
            raise sqs.TryAgain from error
        result = errors[type(error)]
    except tuple(errors) as error:
        result = errors[type(error)]
    except Exception:
        log.exception("Check %s failed", check_id)
        result = UNEXPECTED
    with db.connect() as conn:
        if isinstance(result, str):
            table.save_failure(conn, check_id, result)
        else:
            table.save_result(conn, check_id, result)


def _compare(check: dict) -> checks.Result:
    user_id, plugin_id = check["user_id"], plugins.provider_of(check["llm_model"])
    if not plugin_id:
        raise plugins.ModelUnavailable
    api_key = llm_access.key_for(user_id, plugin_id)
    model = llm_access.ResearchModel(user_id=user_id, plugin_id=plugin_id, api_key=api_key, model=check["llm_model"])
    idea = {"idea": check["description"], "counts": check["counts"], "does_not_count": check["does_not_count"]}
    paper = pdf.copy_to_send(storage.read_pdf(check["s3_key"]))
    return compare(model, paper, check["s3_key"], storage.read_pages(check["s3_key"]), idea)


def _judge(check: dict) -> portfolio_checks.Result:
    model = llm_access.model_for(check["user_id"], "PORTFOLIO_CHECKS")
    if not model:
        raise llm_access.NoKey
    paper = pdf.copy_to_send(storage.read_pdf(check["s3_key"]))
    latest = profiles.list_for_portfolio(check["portfolio_id"])[-1]
    return judge(model, paper, check["s3_key"], storage.read_pages(check["s3_key"]), latest)

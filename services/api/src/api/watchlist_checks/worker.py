"""Runs the checks. The API and the email scans put each PENDING check on a queue, and a Lambda runs them, one each."""

import logging
import os
from uuid import UUID

from api import pdf, sqs
from api.plugins import llm_access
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
UNEXPECTED = "Something went wrong."


def send_waiting() -> None:
    """Call this after adding checks. Sends any that aren't on the queue yet, including ones missed earlier."""
    try:
        with db.connect() as conn:
            waiting = checks.mark_sent(conn)
            messages = [({"watchlist_check_id": str(check["id"])}, check["user_id"]) for check in waiting]
            sqs.send(os.environ["WATCHLIST_CHECKS_QUEUE_URL"], messages)
    except Exception:
        # What the user added is already saved, and these are sent the next time
        log.exception("Could not send the waiting checks")


def handler(event: dict, _context) -> dict:
    """The Lambda."""
    return sqs.receive(
        event,
        os.environ["WATCHLIST_CHECKS_QUEUE_URL"],
        lambda message, tries: run(UUID(message["watchlist_check_id"]), tries),
    )


def run(check_id: UUID, tries: int = 1) -> None:
    with db.connect() as conn:
        if tries > sqs.MAX_TRIES:
            checks.save_failure(conn, check_id, UNEXPECTED)
            return
        check = checks.claim(conn, check_id)
    if not check:  # done, removed, or already running from a second copy of the message
        return
    try:
        result = _compare(check)
    except llm_access.TEMPORARY as error:
        if tries < sqs.MAX_TRIES:
            with db.connect() as conn:
                checks.release(conn, check_id)
            raise sqs.TryAgain from error
        result = ERRORS[type(error)]
    except tuple(ERRORS) as error:
        result = ERRORS[type(error)]
    except Exception:
        log.exception("Check %s failed", check_id)
        result = UNEXPECTED
    with db.connect() as conn:
        if isinstance(result, str):
            checks.save_failure(conn, check_id, result)
        else:
            checks.save_result(conn, check_id, result)


def _compare(check: dict) -> checks.Result:
    model = check["llm_model"]
    plugin_id = plugins.provider_of(model)
    if not plugin_id:
        raise plugins.ModelUnavailable
    api_key = llm_access.key_for(check["user_id"], plugin_id)
    idea = {"idea": check["description"], "counts": check["counts"], "does_not_count": check["does_not_count"]}
    paper = pdf.copy_to_send(storage.read_pdf(check["s3_key"]))
    return compare(plugin_id, api_key, model, paper, storage.read_pages(check["s3_key"]), idea)

"""Runs the PENDING checks in the background, a few at a time. They stay PENDING until they finish, so any that are cut
off, such as by a deploy, run again when the service next starts."""

import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Lock, Thread
from uuid import UUID

from api.plugins import llm_access
from api.research_papers import storage
from api.watchlist_checks import checks
from api.watchlist_checks.compare import compare
from jimmy_common import db, idle, plugins

log = logging.getLogger(__name__)

AT_ONCE = 4
BATCH = 20

# What users see when a check fails
ERRORS = {
    llm_access.NoKey: "Your key for this idea's model was removed.",
    plugins.KeyRejected: "The provider rejected your saved key.",
    plugins.OutOfCredit: "Your account with the provider is out of credit.",
    plugins.RateLimited: "Your account with the provider reached its rate limit.",
    plugins.ModelUnavailable: "Your key can't use this idea's model anymore.",
    plugins.ProviderUnavailable: "The provider didn't give an answer.",
}

_lock = Lock()
_running = False
_wanted = False


def wake() -> None:
    """Call this after adding checks. Returns right away."""
    global _running, _wanted
    with _lock:
        _wanted = True
        if _running:
            return
        _running = True
    Thread(target=_work, daemon=True).start()


def _work() -> None:
    global _running, _wanted
    with idle.busy():
        while True:
            with _lock:
                if not _wanted:
                    _running = False
                    return
                _wanted = False
            try:
                run_pending()
            except Exception:
                log.exception("Stopped running checks. The rest wait until the next one is added, or the next start")


def run_pending() -> None:
    with db.connect() as conn:
        # During a deploy two copies of the service overlap. The second one waits here, so nothing runs twice.
        # Released when the connection closes.
        conn.execute("SELECT pg_advisory_lock(hashtext('run_watchlist_checks'))")
        conn.commit()
        with ThreadPoolExecutor(AT_ONCE) as pool:
            while check_ids := checks.next_pending(conn, BATCH):
                conn.commit()
                list(pool.map(_run, check_ids))


def _run(check_id: UUID) -> None:
    with db.connect() as conn:
        check = checks.get_pending(conn, check_id)
    if not check:
        return
    try:
        result = _compare(check)
    except tuple(ERRORS) as error:
        result = ERRORS[type(error)]
    except Exception:
        log.exception("Check %s failed", check_id)
        result = "Something went wrong."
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
    return compare(plugin_id, api_key, model, storage.read_pages(check["s3_key"]), idea)

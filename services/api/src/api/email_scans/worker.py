"""Finds research papers in users' email. Schedules put a message on a queue for each account, and a Lambda reads its new
emails: first it saves them all to S3, and then it goes through them, so a retry carries on instead of starting over."""

import logging
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from threading import Lock
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError

from api import kimi, pdf, sqs
from api.email_accounts import PROVIDERS
from api.email_accounts.shared import EmailUnavailable, SignInRefused
from api.email_scans import saved_emails, scans
from api.email_scans.download import NoPdf, SiteDown, download_pdf
from api.email_scans.find_links import find_links
from api.email_scans.parse import Email, parse
from api.plugins import llm_access
from api.research_papers import intake, paper_check
from api.uploads import MAX_BYTES
from api.watchlist_checks import worker as watchlist_checks
from jimmy_common import db, keys

log = logging.getLogger(__name__)

AT_ONCE = 8
# Stop starting on emails when the Lambda has this long left, and carry on in a new one
SPARE_SECONDS = 5 * 60

# These can pass by waiting, so the scan tries again
TEMPORARY = (*llm_access.TEMPORARY, EmailUnavailable, kimi.KimiUnavailable, BotoCoreError, ClientError)
# Every email would fail the same way
KEY_PROBLEMS = tuple(error for error in llm_access.ERRORS if error not in llm_access.TEMPORARY)

UNEXPECTED = "Something went wrong."


class _OutOfTime(Exception):
    pass


def handler(event: dict, context) -> dict:
    """The Lambda. It gets one of three messages:
    - {"email_account_id": ...}: scan the account
    - {"email_account_id": ..., "retry_links": true}: try the account's links to sites that were down
    - {"retry_links": true}: once a day, send the message above for each account that has some
    """

    def out_of_time() -> bool:
        return context.get_remaining_time_in_millis() < SPARE_SECONDS * 1000

    return sqs.receive(event, os.environ["EMAIL_SCANS_QUEUE_URL"], partial(_work, out_of_time=out_of_time))


def _work(message: dict, tries: int, out_of_time: Callable[[], bool]) -> None:
    if "email_account_id" not in message:
        with db.connect() as conn:
            accounts = scans.accounts_with_waiting_links(conn)
        _send([({**message, "email_account_id": str(account["id"])}, account["user_id"]) for account in accounts])
    elif message.get("retry_links"):
        if tries <= sqs.MAX_TRIES:
            retry_links(UUID(message["email_account_id"]), out_of_time)
    else:
        scan(UUID(message["email_account_id"]), tries, out_of_time)


def _send(messages: list[tuple[dict, str]]) -> None:
    sqs.send(os.environ["EMAIL_SCANS_QUEUE_URL"], messages)


def scan(account_id: UUID, tries: int = 1, out_of_time: Callable[[], bool] = lambda: False) -> None:
    with db.connect() as conn:
        if tries > sqs.MAX_TRIES:
            scans.fail(conn, account_id, UNEXPECTED)
            return
        account = scans.get_account(conn, account_id)
        current = account and scans.claim(conn, account_id)
    if not current:
        return

    is_last_try = tries == sqs.MAX_TRIES
    try:
        model = llm_access.research_model(account["user_id"])
        if not model:
            raise llm_access.NoKey
        if not current["fetched_at"]:
            current["emails_found"] = _fetch(account, current, out_of_time)
        problems = _read_emails(account, current, model, out_of_time)
    except _OutOfTime:
        with db.connect() as conn:
            scans.release(conn, current["id"])
        _send([({"email_account_id": str(account_id)}, account["user_id"])])
        return
    except SignInRefused:
        with db.connect() as conn:
            scans.mark_needs_sign_in(conn, account_id)
            scans.fail(conn, account_id, f"{PROVIDERS[account['provider']].COMPANY} sign-in expired.")
        return
    except (llm_access.NoKey, *KEY_PROBLEMS) as error:
        _fail(account_id, llm_access.ERRORS.get(type(error), "The user has no key."))
        return
    except TEMPORARY as error:
        log.warning("Scan %s stopped: %s", current["id"], type(error).__name__)
        problems = None
    finally:
        # Papers saved before a problem count too
        watchlist_checks.send_waiting()

    if problems == 0:
        with db.connect() as conn:
            scans.finish(conn, current["id"])
    elif not is_last_try:
        with db.connect() as conn:
            scans.release(conn, current["id"])
        raise sqs.TryAgain
    elif problems is None or problems == current["emails_found"]:
        _fail(account_id, "A service this needs didn't answer.")
    else:
        # One email that never works shouldn't hold up the rest
        with db.connect() as conn:
            scans.finish(conn, current["id"], f"{problems} of {current['emails_found']} emails couldn't be read.")


def retry_links(account_id: UUID, out_of_time: Callable[[], bool] = lambda: False) -> None:
    with db.connect() as conn:
        account = scans.get_account(conn, account_id)
        links = scans.list_waiting_links(conn, account_id) if account else []
    if not links:
        return
    try:
        model = llm_access.research_model(account["user_id"])
    except KEY_PROBLEMS:
        return
    try:
        for link in links:
            if out_of_time():
                break  # the rest are still waiting tomorrow
            _add_paper(account["user_id"], link, lambda link=link: download_pdf(link["url"]), model, Lock())
    except TEMPORARY as error:
        raise sqs.TryAgain from error
    finally:
        watchlist_checks.send_waiting()


def _fail(account_id: UUID, error: str) -> None:
    with db.connect() as conn:
        scans.fail(conn, account_id, error)


def _fetch(account: dict, current: dict, out_of_time: Callable[[], bool]) -> int:
    """Save the new emails to S3. Returns how many there are."""
    credentials = keys.decrypt(account["encrypted_credentials"], account["user_id"], account["provider"])
    mailbox = PROVIDERS[account["provider"]].Mailbox(credentials)
    if mailbox.credentials != credentials:
        encrypted = keys.encrypt(mailbox.credentials, account["user_id"], account["provider"])
        with db.connect() as conn:
            scans.save_credentials(conn, account, encrypted)
    saved = set(saved_emails.list_ids(current["id"]))

    def fetch(message_id: str) -> None:
        if message_id in saved:
            return
        if out_of_time():
            raise _OutOfTime
        message = mailbox.read(message_id)
        if message and current["scanned_from"] <= message.received_at < current["scanned_to"]:
            saved_emails.save(current["id"], message_id, message.raw)

    message_ids = list(mailbox.list_messages(current["scanned_from"], current["scanned_to"]))
    with ThreadPoolExecutor(AT_ONCE) as pool:
        list(pool.map(fetch, message_ids))
    emails_found = len(saved_emails.list_ids(current["id"]))
    with db.connect() as conn:
        scans.save_fetched(conn, current["id"], emails_found)
    return emails_found


def _read_emails(account: dict, current: dict, model: llm_access.ResearchModel, out_of_time: Callable[[], bool]) -> int:
    """Go through the emails still in S3. Returns how many had a problem that may pass."""
    adding = Lock()

    def read(message_id: str) -> bool:
        if out_of_time():
            raise _OutOfTime
        try:
            _read_email(account, current["id"], message_id, model, adding)
        except TEMPORARY as error:
            log.warning("Email %s in scan %s: %s", message_id, current["id"], type(error).__name__)
            return False
        except KEY_PROBLEMS:
            raise
        except Exception:
            log.exception("Skipped email %s in scan %s", message_id, current["id"])
        saved_emails.delete(current["id"], message_id)
        return True

    with ThreadPoolExecutor(AT_ONCE) as pool:
        futures = [pool.submit(read, message_id) for message_id in saved_emails.list_ids(current["id"])]
        try:
            return [future.result() for future in futures].count(False)
        except BaseException:
            pool.shutdown(cancel_futures=True)
            raise


def _read_email(account: dict, scan_id: UUID, message_id: str, model: llm_access.ResearchModel, adding: Lock) -> None:
    email = parse(saved_emails.read(scan_id, message_id))
    with db.connect() as conn:
        papers = scans.list_papers(conn, account["id"], message_id)
    if not papers:
        # Save what the model found right away, so a retry doesn't pay for asking it again
        links, link_versions = find_links(model, email)
        found = [(None, name) for name in email.pdfs] + links
        with db.connect() as conn:
            scans.add_papers(conn, account["id"], scan_id, message_id, found, link_versions)
            papers = scans.list_papers(conn, account["id"], message_id)
    for paper in papers:
        if paper["status"] == "PENDING":
            get_file = partial(download_pdf, paper["url"]) if paper["url"] else partial(_attached, email, paper)
            _add_paper(account["user_id"], paper, get_file, model, adding)


def _attached(email: Email, paper: dict) -> bytes:
    file = email.pdfs[paper["file_name"]]
    if len(file) > MAX_BYTES:
        raise NoPdf("The file is over 25 MB.")
    return file


def _add_paper(
    user_id: str, paper: dict, get_file: Callable[[], bytes], model: llm_access.ResearchModel | None, adding: Lock
) -> None:
    """Get the paper, and save it unless it isn't new or isn't research. Either way, record what happened."""
    prompt_versions = {}
    try:
        paper_id, prompt_versions = intake.add(user_id, paper["file_name"], get_file(), model, adding)
        result = ("SAVED", None, paper_id)
    except SiteDown as error:
        if not paper["is_last_try"]:
            with db.connect() as conn:
                scans.try_later(conn, paper["id"], str(error))
            return
        result = ("FAILED", str(error))
    except NoPdf as error:
        result = ("SKIPPED", str(error))
    except intake.Duplicate as duplicate:
        result, prompt_versions = ("DUPLICATE", None, duplicate.paper_id), duplicate.prompt_versions
    except paper_check.NotResearch as refusal:
        result, prompt_versions = ("NOT_RESEARCH", str(refusal)), refusal.prompt_versions
    except pdf.Unreadable as error:
        result = ("FAILED", str(error))
    except TEMPORARY:
        raise
    except Exception:
        log.exception("Couldn't add email paper %s", paper["id"])
        result = ("FAILED", UNEXPECTED)
    with db.connect() as conn:
        scans.finish_paper(conn, paper["id"], *result, prompt_versions=prompt_versions)

"""What's different about scanning Outlook. The rest is the same for every provider."""

import json
import os
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

import boto3
import httpx
import psycopg
import pytest

from api.email_scans import worker


def rows(sql):
    with psycopg.connect() as conn:
        return conn.execute(sql).fetchall()


def scans():
    return rows("SELECT status, emails_found, error FROM email_scans ORDER BY started_at")


def papers():
    return [name for (name,) in rows("SELECT file_name FROM email_papers WHERE status = 'SAVED' ORDER BY file_name")]


@pytest.fixture
def account(ana, connect, microsoft, kimi, llm):
    connect(provider="OUTLOOK")
    kimi.answer = {"is_research": True, "reason": ""}
    with psycopg.connect() as conn:
        sql = "UPDATE email_accounts SET scan_since = now() - interval '1 day' RETURNING id"
        return conn.execute(sql).fetchone()[0]


@pytest.fixture
def receive(microsoft, make_pdf):
    """An email with a paper named after it."""

    def receive(id, folder="inbox", hours_ago=2.0):
        message = EmailMessage()
        message.set_content("Hello")
        message.add_attachment(make_pdf(id), maintype="application", subtype="pdf", filename=f"Paper {len(id)}.pdf")
        microsoft.emails[id] = (datetime.now(UTC) - timedelta(hours=hours_ago), message.as_bytes())
        microsoft.folders[id] = folder

    return receive


@pytest.fixture
def run_scan(account, run_queue):
    def run(only=None):
        body = json.dumps({"email_account_id": str(account)})
        boto3.client("sqs").send_message(QueueUrl=os.environ["EMAIL_SCANS_QUEUE_URL"], MessageBody=body)
        return run_queue(worker.handler, "EMAIL_SCANS", only)

    return run


def test_saves_papers_from_every_page_and_any_kind_of_id(receive, run_scan):
    for id in ("A", "B=", "C/+", "D-_="):
        receive(id)
    receive("Too old", hours_ago=30)
    run_scan()
    assert (scans(), papers()) == ([("DONE", 4, None)], ["Paper 1.pdf", "Paper 2.pdf", "Paper 3.pdf", "Paper 4.pdf"])


def test_drafts_junk_and_deleted_emails_are_left_out(receive, run_scan, microsoft):
    for id, folder in {"A": "drafts", "B": "junkemail", "C": "deleteditems", "D": "sentitems"}.items():
        receive(id, folder)
    run_scan()
    assert (scans(), microsoft.reads) == ([("DONE", 1, None)], ["D"])


def test_each_scan_signs_in_with_the_newest_credentials(receive, run_scan, microsoft):
    receive("A")
    run_scan()
    run_scan()
    assert [status for status, *_ in scans()] == ["DONE", "DONE"]
    assert microsoft.refreshes == 3


def test_a_scan_does_not_replace_a_newer_sign_in(account, connect, run_scan, microsoft, monkeypatch):
    real_encrypt = worker.keys.encrypt

    def sign_in_first(*args):
        monkeypatch.setattr(worker.keys, "encrypt", real_encrypt)
        connect(provider="OUTLOOK")
        return real_encrypt(*args)

    monkeypatch.setattr(worker.keys, "encrypt", sign_in_first)
    run_scan()
    run_scan()  # the fake only takes the newest
    assert [status for status, *_ in scans()] == ["DONE", "DONE"]


def test_waits_as_long_as_microsoft_asks(receive, run_scan, microsoft, providers):
    receive("A")
    microsoft.read_answers = [httpx.Response(429, headers={"retry-after": "10"}), httpx.Response(503)]
    run_scan()
    assert (scans(), providers.waits) == ([("DONE", 1, None)], [10, 2])


def test_an_email_deleted_during_the_scan_is_skipped(receive, run_scan, microsoft):
    receive("A")
    microsoft.read_answers = [httpx.Response(404)]
    run_scan()
    assert scans() == [("DONE", 0, None)]


def test_an_expired_sign_in_asks_the_user_to_sign_in_again(ana, connect, run_scan, microsoft):
    microsoft.token_answer = (400, {"error": "interaction_required"})
    run_scan()
    assert scans() == [("FAILED", None, "Microsoft sign-in expired.")]
    assert ana.get("/email-accounts").json()[0]["status"] == "NEEDS_SIGN_IN"
    answer = ana.post("/email-accounts/scan")
    assert (answer.status_code, answer.json()["detail"]) == (
        409,
        "Your Microsoft sign-in expired. Sign in again in Plug-ins.",
    )
    microsoft.token_answer = None
    connect(provider="OUTLOOK")
    run_scan()
    assert scans()[1] == ("DONE", 0, None)

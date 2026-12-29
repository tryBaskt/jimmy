"""Emails being scanned, from the schedule's message to the saved papers."""

import json
import os
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

import boto3
import psycopg
import pytest
from botocore.exceptions import ClientError

from api.email_scans import download, worker


def rows(sql):
    with psycopg.connect() as conn:
        return conn.execute(sql).fetchall()


def scans():
    return rows("SELECT status, emails_found, error FROM email_scans ORDER BY started_at")


def papers():
    return rows("SELECT file_name, status, reason FROM email_papers ORDER BY file_name")


def files(prefix):
    found = boto3.client("s3").list_objects_v2(Bucket="papers", Prefix=prefix)
    return [file["Key"] for file in found.get("Contents", [])]


@pytest.fixture
def account(ana, connect, google, kimi, llm):
    """A Gmail account that has been waiting for its first scan for a day."""
    connect()
    kimi.answer = {"is_research": True, "reason": "", "research_paper_name": "Copper outlook"}
    llm.answer = {"papers": []}
    with psycopg.connect() as conn:
        return conn.execute("UPDATE email_accounts SET scan_since = now() - interval '1 day' RETURNING id").fetchone()[
            0
        ]


@pytest.fixture
def receive(google):
    def receive(id, *pdfs, html="Hello", hours_ago=2.0):
        message = EmailMessage()
        message["Subject"], message["From"] = f"Email {id}", "Broker <broker@example.com>"
        message.set_content(html, subtype="html")
        for name, file in pdfs:
            message.add_attachment(file, maintype="application", subtype="pdf", filename=name)
        google.emails[id] = (datetime.now(UTC) - timedelta(hours=hours_ago), message.as_bytes())

    return receive


@pytest.fixture
def run_scan(account, run_queue):
    def run(only=None, send=True, **message):
        if send:
            body = json.dumps(message or {"email_account_id": str(account)})
            boto3.client("sqs").send_message(QueueUrl=os.environ["EMAIL_SCANS_QUEUE_URL"], MessageBody=body)
        return run_queue(worker.handler, "EMAIL_SCANS", only)

    return run


@pytest.fixture
def links(monkeypatch):
    """What each link leads to: a file, or an error."""
    pages = {}

    def open_link(url):
        links.opened.append(url)
        if isinstance(pages[url], Exception):
            raise pages[url]
        return pages[url]

    links = type("Links", (), {"pages": pages, "opened": []})
    monkeypatch.setattr(worker, "download_pdf", open_link)
    return links


def test_saves_attached_papers_and_checks_them_against_the_watchlist(
    ana, account, receive, run_scan, run_checks, add_idea, make_pdf, kimi, llm
):
    add_idea()
    kimi.answer = {"is_research": True, "reason": "", "research_paper_name": "Copper outlook"}
    receive("1", ("Copper.pdf", make_pdf("Copper outlook")))
    receive("2")
    receive("3", ("Too old.pdf", make_pdf("Old")), hours_ago=30)
    receive("4", ("Too new.pdf", make_pdf("New")), hours_ago=-1)
    assert run_scan() == 1
    assert (scans(), papers()) == ([("DONE", 2, None)], [("Copper.pdf", "SAVED", None)])
    assert ([p["file_name"] for p in ana.get("/research-papers").json()], llm.calls) == (["Copper.pdf"], [])
    llm.answer = {"explanation": "", "match_pct": 0, "direction": "NONE", "evidence": []}
    assert (files("temporary/"), run_checks()) == ([], 1)
    [listed] = ana.get("/email-accounts").json()
    assert listed["last_scanned_at"]


def test_exchanges_are_saved_without_the_email(account, receive, run_scan, exchanges):
    receive("1", html='<a href="https://broker.test/copper">Secret copper report</a>')
    run_scan()
    [exchange] = exchanges()
    assert (exchange["feature"], exchange["question"], exchange["left_out"]) == ("EMAIL_SCANS", None, ["question"])
    assert json.loads(exchange["answer"]) == {"papers": []}


def test_a_paper_links_to_the_email_it_was_saved_from(ana, account, receive, run_scan, make_pdf):
    receive("18c2f", ("Copper.pdf", make_pdf("Copper outlook")))
    run_scan()
    receive("18c30", ("Copper again.pdf", make_pdf("Copper outlook")), hours_ago=0)
    run_scan()
    [paper] = ana.get("/research-papers").json()
    source = ana.get(f"/research-papers/{paper['id']}/source").json()
    assert ".pdf?" in source.pop("pdf_url")
    assert source == {
        "type": "EMAIL",
        "url": "https://mail.google.com/mail/?authuser=ana%40example.com#all/18c2f",
    }


def test_the_users_model_picks_the_links_to_open(account, receive, run_scan, links, make_pdf, llm):
    receive("1", html='<a href="https://a.test/home">Home</a> <a href="https://a.test/cava">CAVA: Buy</a>')
    links.pages["https://a.test/cava"] = make_pdf("CAVA")
    llm.answer = {"papers": [{"link": 2, "title": "CAVA: Buy"}, {"link": 9, "title": "Made up"}]}
    run_scan()
    assert (links.opened, papers()) == (["https://a.test/cava"], [("CAVA: Buy.pdf", "SAVED", None)])
    [(_, headers, body)] = llm.calls
    assert (body["model"], headers["authorization"]) == ("claude-opus-5-5", "Bearer sk-ant-made-up-test-key-0000a1b2")
    asked = json.loads(body["messages"][0]["content"])
    assert (asked["text"], asked["links"]) == ("Home [1] CAVA: Buy [2]", {"1": "a.test", "2": "a.test"})


def test_records_why_papers_were_not_saved(account, receive, run_scan, links, make_pdf, llm, kimi, monkeypatch):
    def check(user_id, name, pages):
        if "Invoice" in pages[0]:
            raise worker.paper_check.NotResearch("This is an invoice.", {})
        return None, {}

    monkeypatch.setattr(worker.paper_check, "check_paper", check)
    same = make_pdf("Same")
    receive("1", ("A.pdf", same), ("B.pdf", same), ("C.pdf", make_pdf("Invoice")), ("D.pdf", b"%PDF-broken"))
    receive("2", html='<a href="https://a.test/1">One</a>')
    links.pages["https://a.test/1"] = download.NoPdf("It's a login.")
    llm.answer = {"papers": [{"link": 1, "title": "E"}]}
    run_scan()
    assert papers() == [
        ("A.pdf", "SAVED", None),
        ("B.pdf", "DUPLICATE", None),
        ("C.pdf", "NOT_RESEARCH", "This is an invoice."),
        ("D.pdf", "FAILED", "The file is damaged, or isn't a PDF."),
        ("E.pdf", "SKIPPED", "It's a login."),
    ]
    assert rows("SELECT count(DISTINCT research_paper_id) FROM email_papers") == [(1,)]


def test_a_scan_continues_where_the_last_one_ended(account, receive, run_scan, make_pdf, google):
    receive("1", ("One.pdf", make_pdf("One")))
    run_scan()
    with psycopg.connect() as conn:
        conn.execute("UPDATE email_scans SET scanned_to = scanned_to - interval '1 hour'")
    receive("2", ("Two.pdf", make_pdf("Two")), hours_ago=0.5)
    run_scan()
    assert (scans(), len(papers())) == ([("DONE", 1, None), ("DONE", 1, None)], 2)


def test_a_retry_does_not_fetch_or_pay_again(account, receive, run_scan, links, make_pdf, llm, google, kimi):
    receive("1", html='<a href="https://a.test/1">One</a>')
    links.pages["https://a.test/1"] = make_pdf("One")
    llm.answer = {"papers": [{"link": 1, "title": "One"}]}
    kimi.answer = "not json"
    run_scan(only=1)
    assert (scans(), papers()) == ([("RUNNING", 1, None)], [("One.pdf", "PENDING", None)])
    kimi.answer = {"is_research": True, "reason": "", "research_paper_name": "Copper outlook"}
    run_scan(send=False)
    assert (scans(), papers()) == ([("DONE", 1, None)], [("One.pdf", "SAVED", None)])
    assert (len(google.reads), len(llm.calls)) == (1, 1)


def test_a_failed_fetch_keeps_what_it_got(account, receive, run_scan, google, make_pdf):
    for id in "123":
        receive(id)
    google.fail_reads = 1000
    run_scan(only=1)
    assert scans() == [("RUNNING", None, None)]
    google.fail_reads = 0
    run_scan(send=False)
    assert scans() == [("DONE", 3, None)]


def test_a_scan_that_keeps_failing_is_covered_by_the_next_one(account, receive, run_scan, llm, make_pdf):
    receive("1", html='<a href="https://a.test/1">One</a>')
    llm.status, llm.error = 500, {"type": "api_error", "message": ""}
    assert run_scan() == 3
    assert scans() == [("FAILED", 1, "A service this needs didn't answer.")]
    llm.status = 200
    run_scan()
    assert scans()[1] == ("DONE", 1, None)


def test_one_bad_email_does_not_hold_up_the_rest(account, receive, run_scan, llm, make_pdf):
    receive("1", html='<a href="https://a.test/1">One</a>')
    receive("2", ("Two.pdf", make_pdf("Two")))
    llm.answer = "not json"
    assert run_scan() == 3
    assert (scans(), papers()) == (
        [("DONE", 2, "1 of 2 emails couldn't be read.")],
        [("Two.pdf", "SAVED", None)],
    )


def test_a_rejected_key_stops_the_scan_at_once(account, receive, run_scan, llm):
    receive("1", html='<a href="https://a.test/1">One</a>')
    llm.status, llm.error = 401, {"type": "authentication_error", "message": ""}
    assert run_scan() == 1
    assert scans() == [("FAILED", 1, "The provider rejected your saved key.")]


def test_an_expired_sign_in_asks_the_user_to_sign_in_again(ana, account, receive, run_scan, google, connect):
    receive("1")
    google.token_answer = (400, {"error": "invalid_grant"})
    assert run_scan() == 1
    assert ana.get("/email-accounts").json()[0]["status"] == "NEEDS_SIGN_IN"
    run_scan()
    assert scans() == [("FAILED", None, "Google sign-in expired.")]

    google.token_answer = None
    connect()
    run_scan()
    assert scans()[1] == ("DONE", 1, None)


def test_nothing_is_scanned_without_a_key_or_twice_at_once(ana, account, receive, run_scan, google):
    receive("1")
    ana.delete("/plugins/anthropic/key")
    run_scan()
    assert (scans(), google.reads) == ([], [])
    with psycopg.connect() as conn:
        conn.execute("UPDATE email_accounts SET scan_since = now() - interval '1 day'")
        conn.execute(
            "INSERT INTO email_scans (email_account_id, scanned_from, scanned_to, claimed_at)"
            " SELECT id, now(), now(), now() FROM email_accounts"
        )
    run_scan()
    assert (scans(), google.reads) == ([("RUNNING", None, None)], [])


def test_a_long_scan_carries_on_in_another_lambda(account, receive, run_scan, run_queue, make_pdf):
    receive("1", ("One.pdf", make_pdf("One")))
    run_queue.context.milliseconds = 1000
    assert run_scan(only=1) == 1
    assert scans() == [("RUNNING", None, None)]
    run_queue.context.milliseconds = 900_000
    assert run_scan(send=False) == 1
    assert scans() == [("DONE", 1, None)]


def test_the_user_can_scan_now(ana, account, receive, run_scan, make_pdf):
    receive("1", ("One.pdf", make_pdf("One")))

    def status():
        return [listed["scan_status"] for listed in ana.get("/email-accounts").json()]

    assert status() == [None]
    assert ana.post("/email-accounts/scan").status_code == 204
    assert ana.post("/email-accounts/scan").status_code == 204  # a second click doesn't start another
    assert status() == ["RUNNING"]
    assert run_scan(send=False) == 1
    assert (status(), scans(), papers()) == (["DONE"], [("DONE", 1, None)], [("One.pdf", "SAVED", None)])


def test_an_email_from_seconds_ago_is_found(ana, account, receive, run_scan, make_pdf):
    with psycopg.connect() as conn:
        conn.execute("UPDATE email_accounts SET scan_since = now() - interval '30 seconds'")
    receive("1", ("One.pdf", make_pdf("One")), hours_ago=5 / 3600)
    ana.post("/email-accounts/scan")
    run_scan(send=False)
    assert papers() == [("One.pdf", "SAVED", None)]


def test_an_email_that_the_last_scan_just_missed_is_found_once(account, receive, run_scan, make_pdf):
    receive("1", ("One.pdf", make_pdf("One")), hours_ago=20 / 3600)
    run_scan()
    receive("2", ("Late.pdf", make_pdf("Late")), hours_ago=10 / 3600)
    run_scan()
    run_scan()
    assert papers() == [("Late.pdf", "SAVED", None), ("One.pdf", "SAVED", None)]


def test_scanning_now_says_what_is_missing(ana, account):
    def refusal(**options):
        answer = ana.post("/email-accounts/scan", **options)
        return answer.status_code, answer.json()["detail"]

    missing = (409, "Connect Gmail, and add an Anthropic or OpenAI key, in Plug-ins first.")
    assert refusal(headers={"x-user-id": "ben"}) == missing
    with psycopg.connect() as conn:
        conn.execute("UPDATE email_accounts SET status = 'NEEDS_SIGN_IN'")
    assert refusal() == (409, "Your Google sign-in expired. Sign in again in Plug-ins.")
    ana.delete("/plugins/anthropic/key")
    assert refusal() == missing


def test_no_scan_is_left_waiting_if_the_queue_is_down(ana, account, monkeypatch):
    monkeypatch.setenv("EMAIL_SCANS_QUEUE_URL", "https://sqs.us-east-1.amazonaws.com/123456789012/missing")
    with pytest.raises(ClientError):
        ana.post("/email-accounts/scan")
    assert scans() == []


def test_links_to_a_site_that_is_down_are_tried_daily_for_3_days(
    account, receive, run_scan, links, make_pdf, llm, kimi
):
    receive("1", html='<a href="https://a.test/1">One</a> <a href="https://a.test/2">Two</a>')
    links.pages |= {f"https://a.test/{n}": download.SiteDown("The site answered 503.") for n in (1, 2)}
    llm.answer = {"papers": [{"link": 1, "title": "One"}, {"link": 2, "title": "Two"}]}
    run_scan()
    assert scans() == [("DONE", 1, None)]
    assert papers() == [(f"{name}.pdf", "PENDING", "The site answered 503.") for name in ("One", "Two")]
    assert run_scan(retry_links=True) == 1  # too soon

    def pass_time(time):
        with psycopg.connect() as conn:
            conn.execute(
                "UPDATE email_papers SET updated_at = updated_at - %s::interval, retry_until = retry_until - %s::interval",
                (time, time),
            )

    pass_time("1 day")
    links.pages["https://a.test/1"] = make_pdf("One")
    assert run_scan(retry_links=True) == 2
    assert papers() == [("One.pdf", "SAVED", None), ("Two.pdf", "PENDING", "The site answered 503.")]
    pass_time("2 days")
    run_scan(retry_links=True)
    assert papers()[1] == ("Two.pdf", "FAILED", "The site answered 503.")
    assert len(llm.calls) == 1


def test_the_prompt_versions_behind_each_paper(account, receive, run_scan, links, make_pdf, llm, kimi):
    def answer(body):
        asked = json.loads(body["messages"][0]["content"])
        return {"papers": [{"link": 1, "title": "Linked"}]} if "links" in asked else {"same_paper": "YES"}

    llm.answer = answer
    receive("1", ("Attached.pdf", make_pdf("One")))
    run_scan()
    receive("2", html='<a href="https://a.test/1">Two</a>', hours_ago=10 / 3600)
    links.pages["https://a.test/1"] = make_pdf("Two")
    run_scan()
    kimi.answer = {"is_research": False, "reason": "This is an invoice.", "research_paper_name": ""}
    receive("3", ("Invoice.pdf", make_pdf("Three")), hours_ago=10 / 3600)
    run_scan()
    assert rows("SELECT file_name, status, prompt_versions FROM email_papers ORDER BY file_name") == [
        ("Attached.pdf", "SAVED", {"check_is_research_paper": 1}),
        ("Invoice.pdf", "NOT_RESEARCH", {"check_is_research_paper": 1}),
        (
            "Linked.pdf",
            "DUPLICATE",
            {"find_research_links_in_email": 1, "check_is_research_paper": 1, "check_possible_duplicate": 1},
        ),
    ]

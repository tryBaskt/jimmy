"""What users do in Jimmy is saved."""

from uuid import uuid4

import boto3
import psycopg
import pytest


def events():
    with psycopg.connect() as conn:
        rows = conn.execute("SELECT user_id, action, item_id::text, details FROM events ORDER BY created_at")
        return [(action, item_id, details) for user_id, action, item_id, details in rows if user_id == "ana"]


def test_saves_what_is_done_to_ideas_and_papers(ana, add_idea, add_paper):
    idea, paper = add_idea()["id"], add_paper().json()["id"]
    assert add_paper().status_code == 409
    for _ in range(2):
        ana.delete(f"/watchlist/{idea}")
    assert events() == [
        ("IDEA_ADDED", idea, {}),
        ("PAPER_UPLOADED", paper, {}),
        ("IDEA_REMOVED", idea, {"name": "Copper shortage"}),
    ]


def test_saves_what_is_done_to_notes(ana):
    note = ana.post("/notes", json={"name": "Ideas"}).json()["id"]
    ana.put(f"/notes/{note}", json={"name": "Rates"})
    assert events() == [("NOTE_CREATED", note, {}), ("NOTE_RENAMED", note, {"old_name": "Ideas", "new_name": "Rates"})]


def test_saves_what_is_done_to_portfolios(ana, make_pdf):
    portfolio = ana.post("/portfolios", json={"name": "Long-term"}).json()["id"]
    assert ana.post("/portfolios", json={"name": "Long-term"}).status_code == 409

    def upload():
        file_id = ana.post(f"/portfolios/{portfolio}/reports/upload-link").json()["upload_id"]
        file = make_pdf("Statement for October 2026")
        boto3.client("s3").put_object(Bucket="reports", Key=f"temporary/ana/{file_id}.pdf", Body=file)
        body = {"files": [{"file_id": file_id, "file_name": "October.pdf"}]}
        return ana.post(f"/portfolios/{portfolio}/uploads", json=body).json()["refused"]

    assert upload() == []
    assert len(upload()) == 1  # already there, so nothing was added
    created, uploaded = events()
    assert created == ("PORTFOLIO_CREATED", portfolio, {})
    assert uploaded[:2] == ("STATEMENTS_UPLOADED", portfolio)
    assert list(uploaded[2]) == ["upload_id"]


def test_the_website_reports_what_is_opened(ana, add_paper):
    paper = add_paper().json()["id"]
    note = ana.post("/notes", json={"name": "Ideas"}).json()["id"]
    portfolio = ana.post("/portfolios", json={"name": "Long-term"}).json()["id"]
    opened = [
        ("PAPER_OPENED", paper),
        ("PAPER_SOURCE_OPENED", paper),
        ("NOTE_OPENED", note),
        ("PROFILE_OPENED", portfolio),
    ]
    for action, item_id in opened:
        assert ana.post("/events", json={"action": action, "item_id": item_id}).status_code == 204
    assert [event[:2] for event in events()][3:] == opened


@pytest.mark.parametrize(("action", "status"), [("NOTE_OPENED", 404), ("IDEA_ADDED", 422)])
def test_refuses_other_reports(ana, action, status):
    ben = {"x-user-id": "ben"}
    note = ana.post("/notes", json={"name": "Mine"}, headers=ben).json()["id"]
    for item_id in (note, str(uuid4())):
        assert ana.post("/events", json={"action": action, "item_id": item_id}).status_code == status
    assert events() == []

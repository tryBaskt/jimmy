from uuid import uuid4

import boto3
import psycopg

OTHER = {"x-user-id": "ben"}


def test_portfolios_are_listed_with_their_latest_month(ana, portfolio, add_upload):
    assert ana.get("/portfolios").json() == [{"id": portfolio, "name": "Long-term", "latest_month": None}]
    add_upload("2026-10", "2026-09")
    assert ana.get("/portfolios").json()[0]["latest_month"] == "2026-10"
    assert ana.get("/portfolios", headers=OTHER).json() == []


def test_names_are_unique_for_each_user(ana, portfolio):
    assert ana.post("/portfolios", json={"name": " Long-term "}).status_code == 409
    assert ana.post("/portfolios", json={"name": " "}).status_code == 422
    assert ana.post("/portfolios", json={"name": "Long-term"}, headers=OTHER).status_code == 201


def test_nobody_else_can_use_a_portfolio(ana, portfolio):
    body = {"files": [{"file_id": str(uuid4()), "file_name": "a.pdf"}]}
    assert ana.get(f"/portfolios/{portfolio}", headers=OTHER).status_code == 404
    assert ana.post(f"/portfolios/{portfolio}/reports/upload-link", headers=OTHER).status_code == 404
    assert ana.post(f"/portfolios/{portfolio}/uploads", json=body, headers=OTHER).status_code == 404


def test_uploading_needs_an_llm_key(ana, portfolio):
    ana.delete("/plugins/anthropic/key")
    assert ana.post(f"/portfolios/{portfolio}/reports/upload-link").status_code == 409


def test_a_new_report_waits_to_be_read(ana, add_upload, details):
    assert add_upload("2026-10") == {}
    found = details()
    [report] = found["reports"]
    assert (report["file_name"], report["report_month"], report["status"]) == ("2026-10.pdf", "2026-10", "PENDING")
    assert "/reports/" in report["url"]
    assert found["profile"] is None
    assert found["decisions"] == []
    left = [file["Key"] for file in boto3.client("s3").list_objects_v2(Bucket="reports")["Contents"]]
    assert len(left) == 1  # the upload is gone, and the saved report is there


def test_refused_files_are_left_out(ana, portfolio, add_upload, details):
    add_upload("2026-10")
    refused = add_upload("2026-10", "2026-09", broken=b"not a pdf")
    assert refused == {"broken.pdf": "The file is damaged, or isn't a PDF.", "2026-10.pdf": "You already added it."}
    missing = {"files": [{"file_id": str(uuid4()), "file_name": "a.pdf"}]}
    answer = ana.post(f"/portfolios/{portfolio}/uploads", json=missing)
    assert answer.json() == {"refused": [{"file_name": "a.pdf", "reason": "It didn't upload. Try again."}]}
    assert [report["file_name"] for report in details()["reports"]] == ["2026-10.pdf", "2026-09.pdf"]
    with psycopg.connect() as conn:  # the upload with nothing in it isn't kept
        assert conn.execute("SELECT count(*) FROM portfolio_uploads").fetchone() == (2,)


def test_an_upload_has_a_limit(ana, portfolio):
    file = {"file_id": str(uuid4()), "file_name": "a.pdf"}
    for files in ([], [file] * 25):
        assert ana.post(f"/portfolios/{portfolio}/uploads", json={"files": files}).status_code == 422


def test_a_report_is_sent_later_if_the_queue_is_down(add_upload, run_reports, model, details, monkeypatch):
    from api.portfolios import worker

    with monkeypatch.context() as patch:
        patch.setenv("PORTFOLIO_REPORTS_QUEUE_URL", "https://sqs.us-east-1.amazonaws.com/123456789012/missing")
        assert add_upload("2026-10") == {}
    with psycopg.connect() as conn:
        assert conn.execute("SELECT sent_at FROM portfolio_reports").fetchone() == (None,)
    worker.send_waiting()
    run_reports()
    assert details()["reports"][0]["status"] == "DONE"

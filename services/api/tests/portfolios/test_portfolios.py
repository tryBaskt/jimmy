from uuid import uuid4

import boto3
import psycopg

OTHER = {"x-user-id": "ben"}


def test_portfolios_are_listed_with_their_latest_month(ana, portfolio, add_report):
    assert ana.get("/portfolios").json() == [{"id": portfolio, "name": "Long-term", "latest_month": None}]
    add_report("2026-10")
    add_report("2026-09")
    assert ana.get("/portfolios").json()[0]["latest_month"] == "2026-10"
    assert ana.get("/portfolios", headers=OTHER).json() == []


def test_names_are_unique_for_each_user(ana, portfolio):
    assert ana.post("/portfolios", json={"name": " Long-term "}).status_code == 409
    assert ana.post("/portfolios", json={"name": " "}).status_code == 422
    assert ana.post("/portfolios", json={"name": "Long-term"}, headers=OTHER).status_code == 201


def test_nobody_else_can_use_a_portfolio(ana, portfolio):
    body = {"upload_id": str(uuid4()), "file_name": "a.pdf"}
    assert ana.get(f"/portfolios/{portfolio}", headers=OTHER).status_code == 404
    assert ana.post(f"/portfolios/{portfolio}/reports/upload-link", headers=OTHER).status_code == 404
    assert ana.post(f"/portfolios/{portfolio}/reports", json=body, headers=OTHER).status_code == 404


def test_uploading_needs_an_llm_key(ana, portfolio):
    ana.delete("/plugins/anthropic/key")
    assert ana.post(f"/portfolios/{portfolio}/reports/upload-link").status_code == 409


def test_a_new_report_waits_to_be_read(ana, add_report, details):
    assert add_report("2026-10").status_code == 204
    found = details()
    [report] = found["reports"]
    assert (report["file_name"], report["report_month"], report["status"]) == ("2026-10.pdf", "2026-10", "PENDING")
    assert "/reports/" in report["url"]
    assert found["profile"] is None
    assert found["decisions"] == []
    left = [file["Key"] for file in boto3.client("s3").list_objects_v2(Bucket="reports")["Contents"]]
    assert len(left) == 1  # the upload is gone, and the saved report is there


def test_refused_files(ana, portfolio, add_report, details):
    add_report("2026-10")
    assert add_report("2026-10").status_code == 409
    broken = add_report("2026-10", file=b"not a pdf")
    assert (broken.status_code, broken.json()["detail"]) == (400, "The file is damaged, or isn't a PDF.")
    missing = {"upload_id": str(uuid4()), "file_name": "a.pdf"}
    assert ana.post(f"/portfolios/{portfolio}/reports", json=missing).status_code == 404
    assert len(details()["reports"]) == 1


def test_a_report_is_sent_later_if_the_queue_is_down(add_report, run_reports, model, details, monkeypatch):
    from api.portfolios import worker

    with monkeypatch.context() as patch:
        patch.setenv("PORTFOLIO_REPORTS_QUEUE_URL", "https://sqs.us-east-1.amazonaws.com/123456789012/missing")
        assert add_report("2026-10").status_code == 204
    with psycopg.connect() as conn:
        assert conn.execute("SELECT sent_at FROM portfolio_reports").fetchone() == (None,)
    worker.send_waiting()
    run_reports()
    assert details()["reports"][0]["status"] == "DONE"

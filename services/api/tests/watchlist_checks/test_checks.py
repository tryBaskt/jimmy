"""Papers and ideas being checked against each other, from start to finish."""

import base64
import os

import boto3
import psycopg
import pytest

from api import pdf
from api.watchlist_checks import worker


def results(client, paper):
    return client.get(f"/research-papers/{paper['id']}/checks").json()["ideas"]


def statuses():
    with psycopg.connect() as conn:
        return [row[0] for row in conn.execute("SELECT status FROM watchlist_check ORDER BY created_at")]


def test_a_new_paper_is_checked_against_every_idea(ana, add_idea, add_paper, llm, run_checks):
    add_idea("Copper shortage", counts="Mine supply")
    add_idea("Luxury slowdown")
    paper = add_paper().json()
    assert paper["checks"] == {"pending": 2, "done": 0, "failed": 0}
    assert {check["status"] for check in results(ana, paper)} == {"PENDING"}

    run_checks()
    [listed] = ana.get("/research-papers").json()
    assert listed["checks"] == {"pending": 0, "done": 2, "failed": 0}
    assert listed["matches"] == [
        {"idea_name": "Copper shortage", "match_pct": 92},
        {"idea_name": "Luxury slowdown", "match_pct": 92},
    ]
    [copper, _] = results(ana, paper)
    assert copper | {"id": ""} == {
        "id": "",
        "idea_name": "Copper shortage",
        "status": "DONE",
        "match_pct": 92,
        "direction": "SUPPORTS",
        "explanation": "It forecasts a copper deficit.",
        "evidence": [{"quote": "The refined market moves into a deficit in 2027.", "page": 2}],
        "error": None,
    }
    _, headers, body = next(call for call in llm.calls if "Mine supply" in call[2]["messages"][0]["content"][1]["text"])
    assert (headers["authorization"], body["model"]) == ("Bearer sk-ant-made-up-test-key-0000a1b2", "claude-sonnet-5-6")
    source = body["messages"][0]["content"][0]["source"]
    assert source["media_type"] == "application/pdf"
    assert pdf.read_pages(base64.b64decode(source["data"]))[1] == "The refined market moves into a deficit in 2027."


def test_people_with_only_an_openai_key_get_gpt_which_reads_the_pdf_too(ana, add_idea, add_paper, llm, run_checks):
    add_idea()
    add_paper()
    ana.put("/plugins/openai/key", json={"api_key": "sk-made-up-test-key-0000a1b2"})
    ana.delete("/plugins/anthropic/key")
    run_checks()
    with psycopg.connect() as conn:
        assert conn.execute("SELECT status, llm_model FROM watchlist_check").fetchall() == [("DONE", "gpt-6.2-sol")]
    [file, _] = llm.calls[-1][2]["input"][0]["content"]
    kind, data = file["file_data"].split(",")
    assert (file["type"], kind) == ("input_file", "data:application/pdf;base64")
    assert pdf.read_pages(base64.b64decode(data))[0] == "Copper outlook"


def test_a_new_idea_is_checked_against_every_paper(ana, add_idea, add_paper, llm, run_checks):
    add_paper("One")
    add_paper("Two")
    add_paper("Bens", user="ben")
    add_idea()
    assert statuses() == ["PENDING", "PENDING"]
    run_checks()
    assert [paper["checks"]["done"] for paper in ana.get("/research-papers").json()] == [1, 1]
    assert ana.get("/research-papers", headers={"x-user-id": "ben"}).json()[0]["checks"]["done"] == 0


def test_only_matches_of_at_least_50_are_listed_and_results_are_best_first(ana, add_idea, add_paper, run_checks):
    for name in ("Low", "Fifty", "High", "Unfinished"):
        add_idea(name)
    paper = add_paper().json()
    with psycopg.connect() as conn:
        for name, pct in (("Low", 49), ("Fifty", 50), ("High", 90)):
            conn.execute(
                "UPDATE watchlist_check SET status = 'DONE', match_pct = %s"
                " WHERE watchlist_id = (SELECT id FROM research_watchlist WHERE name = %s)",
                (pct, name),
            )
    [listed] = ana.get("/research-papers").json()
    assert [(match["idea_name"], match["match_pct"]) for match in listed["matches"]] == [("High", 90), ("Fifty", 50)]
    assert [check["idea_name"] for check in results(ana, paper)] == ["High", "Fifty", "Low", "Unfinished"]


def test_removing_an_idea_stops_its_checks_and_hides_its_results(ana, add_idea, add_paper, llm, run_checks):
    done = add_idea("Done")
    paper = add_paper().json()
    run_checks()
    waiting = add_idea("Waiting")
    asked = len(llm.calls)
    ana.delete(f"/watchlist/{done['id']}", headers={"x-user-id": "ben"})
    assert statuses() == ["DONE", "PENDING"]

    for idea in (done, waiting):
        ana.delete(f"/watchlist/{idea['id']}")
    run_checks()
    assert statuses() == ["WATCHLIST_DELETED", "WATCHLIST_DELETED"]
    assert (len(llm.calls), results(ana, paper)) == (asked, [])
    [listed] = ana.get("/research-papers").json()
    assert (listed["checks"], listed["matches"]) == ({"pending": 0, "done": 0, "failed": 0}, [])

    ana.delete(f"/watchlist/{done['id']}")
    add_idea("Done")
    assert statuses().count("PENDING") == 1


def test_an_idea_removed_during_its_check_stays_removed(ana, add_idea, add_paper, llm, monkeypatch, run_checks):
    idea = add_idea()
    add_paper()
    compare = worker.compare

    def remove_first(*args):
        ana.delete(f"/watchlist/{idea['id']}")
        return compare(*args)

    monkeypatch.setattr(worker, "compare", remove_first)
    run_checks()
    assert statuses() == ["WATCHLIST_DELETED"]


@pytest.mark.parametrize(
    ("status", "message"),
    [(401, "The provider rejected your saved key."), (500, "The provider didn't give an answer.")],
)
def test_a_failed_check_says_why(ana, add_idea, add_paper, llm, status, message, run_checks):
    add_idea()
    paper = add_paper().json()
    llm.status, llm.error = status, {"type": "x", "message": "secret details"}
    run_checks()
    [check] = results(ana, paper)
    assert (check["status"], check["error"], check["match_pct"]) == ("FAILED", message, None)
    assert ana.get("/research-papers").json()[0]["checks"] == {"pending": 0, "done": 0, "failed": 1}


def test_a_removed_key_and_an_unexpected_error_fail_only_their_own_checks(
    ana, add_idea, add_paper, llm, monkeypatch, run_checks
):
    add_idea()
    paper = add_paper().json()
    ana.delete("/plugins/anthropic/key")
    run_checks()
    assert results(ana, paper)[0]["error"] == "You don't have an Anthropic or OpenAI key saved."
    assert llm.calls == []

    ana.put("/plugins/anthropic/key", json={"api_key": "sk-ant-made-up-test-key-0000a1b2"})
    add_paper("Another")
    monkeypatch.setattr(worker, "compare", lambda *_: 1 / 0)
    run_checks()
    assert statuses() == ["FAILED", "FAILED"]


def waiting_messages():
    sqs, url = boto3.client("sqs"), os.environ["WATCHLIST_CHECKS_QUEUE_URL"]
    names = ["ApproximateNumberOfMessages"]
    return int(sqs.get_queue_attributes(QueueUrl=url, AttributeNames=names)["Attributes"][names[0]])


def test_a_check_that_fails_for_now_is_tried_3_times(ana, add_idea, add_paper, llm, run_checks):
    add_idea()
    paper = add_paper().json()
    llm.status, llm.error = 429, {"type": "rate_limit_error", "message": ""}
    assert run_checks(only=2) == 2
    assert statuses() == ["PENDING"]
    llm.status = 200
    run_checks()
    assert (statuses(), len(llm.calls)) == (["DONE"], 3)

    add_idea("Another")
    llm.status = 500
    assert run_checks() == 3
    assert [check["error"] for check in results(ana, paper)] == [None, "The provider didn't give an answer."]


def test_a_check_that_can_never_work_is_only_tried_once(ana, add_idea, add_paper, llm, run_checks):
    add_idea()
    add_paper()
    llm.status, llm.error = 401, {"type": "authentication_error", "message": ""}
    assert (run_checks(), statuses()) == (1, ["FAILED"])


def test_a_second_copy_of_a_message_does_not_pay_for_the_check_again(ana, add_idea, add_paper, llm, run_checks):
    add_idea()
    add_paper()
    with psycopg.connect() as conn:
        conn.execute("UPDATE watchlist_check SET sent_at = NULL")
    worker.send_waiting()
    assert (run_checks(), len(llm.calls), statuses()) == (2, 1, ["DONE"])


def test_a_check_another_lambda_is_running_is_left_alone_until_it_was_cut_off(
    ana, add_idea, add_paper, llm, run_checks
):
    add_idea()
    add_paper()
    with psycopg.connect() as conn:
        [id] = conn.execute("UPDATE watchlist_check SET claimed_at = now() RETURNING id").fetchone()
    worker.run(id)
    assert (statuses(), llm.calls) == (["PENDING"], [])
    with psycopg.connect() as conn:
        conn.execute("UPDATE watchlist_check SET claimed_at = now() - interval '16 minutes'")
    worker.run(id)
    assert statuses() == ["DONE"]


def test_a_check_that_was_cut_off_every_time_fails(ana, add_idea, add_paper, llm):
    add_idea()
    add_paper()
    with psycopg.connect() as conn:
        [id] = conn.execute("UPDATE watchlist_check SET claimed_at = now() RETURNING id").fetchone()
    worker.run(id, tries=4)
    assert (statuses(), llm.calls) == (["FAILED"], [])


def test_checks_are_sent_later_if_the_queue_is_down(ana, add_idea, add_paper, monkeypatch, llm, run_checks):
    add_idea()
    with monkeypatch.context() as patch:
        patch.setattr(worker.sqs, "send", lambda *_: 1 / 0)
        assert add_paper().status_code == 201
    assert waiting_messages() == 0
    worker.send_waiting()  # the service does this when it starts
    worker.send_waiting()
    assert waiting_messages() == 1


def test_the_lambda_waits_for_the_database_to_wake_up(ana, add_idea, add_paper, llm, run_checks, data_api, monkeypatch):
    monkeypatch.setattr("jimmy_common.data_api.time.sleep", lambda _: None)
    add_idea()
    add_paper()
    data_api.resuming = 3
    run_checks()
    assert statuses() == ["DONE"]

"""Papers and ideas being checked against each other, from start to finish."""

import time

import psycopg
import pytest

from api.watchlist_checks import checks, worker
from jimmy_common import db


def results(client, paper):
    return client.get(f"/research-papers/{paper['id']}/checks").json()


def statuses():
    with psycopg.connect() as conn:
        return [row[0] for row in conn.execute("SELECT status FROM watchlist_check ORDER BY created_at")]


def test_a_new_paper_is_checked_against_every_idea(ana, add_idea, add_paper, llm):
    add_idea("Copper shortage", counts="Mine supply")
    add_idea("Luxury slowdown")
    paper = add_paper().json()
    assert paper["checks"] == {"pending": 2, "done": 0, "failed": 0}
    assert {check["status"] for check in results(ana, paper)} == {"PENDING"}

    worker.run_pending()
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
    _, headers, body = next(call for call in llm.calls if "Mine supply" in call[2]["messages"][0]["content"])
    assert (headers["authorization"], body["model"]) == ("Bearer sk-ant-made-up-test-key-0000a1b2", "claude-sonnet-5-6")
    assert '<page number="2">\nThe refined market' in body["messages"][0]["content"]


def test_a_new_idea_is_checked_against_every_paper(ana, add_idea, add_paper, llm):
    add_paper("One")
    add_paper("Two")
    add_paper("Bens", user="ben")
    add_idea()
    assert statuses() == ["PENDING", "PENDING"]
    worker.run_pending()
    assert [paper["checks"]["done"] for paper in ana.get("/research-papers").json()] == [1, 1]
    assert ana.get("/research-papers", headers={"x-user-id": "ben"}).json()[0]["checks"]["done"] == 0


def test_only_matches_of_at_least_50_are_listed_and_results_are_best_first(ana, add_idea, add_paper):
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


def test_removing_an_idea_stops_its_checks_and_hides_its_results(ana, add_idea, add_paper, llm):
    done = add_idea("Done")
    paper = add_paper().json()
    worker.run_pending()
    waiting = add_idea("Waiting")
    asked = len(llm.calls)
    ana.delete(f"/watchlist/{done['id']}", headers={"x-user-id": "ben"})
    assert statuses() == ["DONE", "PENDING"]

    for idea in (done, waiting):
        ana.delete(f"/watchlist/{idea['id']}")
    worker.run_pending()
    assert statuses() == ["WATCHLIST_DELETED", "WATCHLIST_DELETED"]
    assert (len(llm.calls), results(ana, paper)) == (asked, [])
    [listed] = ana.get("/research-papers").json()
    assert (listed["checks"], listed["matches"]) == ({"pending": 0, "done": 0, "failed": 0}, [])

    ana.delete(f"/watchlist/{done['id']}")
    add_idea("Done")
    assert statuses().count("PENDING") == 1


def test_an_idea_removed_during_its_check_stays_removed(ana, add_idea, add_paper, llm, monkeypatch):
    idea = add_idea()
    add_paper()
    compare = worker.compare

    def remove_first(*args):
        ana.delete(f"/watchlist/{idea['id']}")
        return compare(*args)

    monkeypatch.setattr(worker, "compare", remove_first)
    worker.run_pending()
    assert statuses() == ["WATCHLIST_DELETED"]


@pytest.mark.parametrize(
    ("status", "message"),
    [(401, "The provider rejected your saved key."), (500, "The provider didn't give an answer.")],
)
def test_a_failed_check_says_why(ana, add_idea, add_paper, llm, status, message):
    add_idea()
    paper = add_paper().json()
    llm.status, llm.error = status, {"type": "x", "message": "secret details"}
    worker.run_pending()
    [check] = results(ana, paper)
    assert (check["status"], check["error"], check["match_pct"]) == ("FAILED", message, None)
    assert ana.get("/research-papers").json()[0]["checks"] == {"pending": 0, "done": 0, "failed": 1}


def test_a_removed_key_and_an_unexpected_error_fail_only_their_own_checks(ana, add_idea, add_paper, llm, monkeypatch):
    add_idea()
    paper = add_paper().json()
    ana.delete("/plugins/anthropic/key")
    worker.run_pending()
    assert results(ana, paper)[0]["error"] == "Your key for this idea's model was removed."
    assert llm.calls == []

    ana.put("/plugins/anthropic/key", json={"api_key": "sk-ant-made-up-test-key-0000a1b2"})
    add_paper("Another")
    monkeypatch.setattr(worker, "compare", lambda *_: 1 / 0)
    worker.run_pending()
    assert statuses() == ["FAILED", "FAILED"]


def test_users_take_turns(ana, add_idea, add_paper, provider):
    for name in ("One", "Two", "Three"):
        add_idea(name)
    add_paper()
    ben = {"x-user-id": "ben"}
    ana.put("/plugins/anthropic/key", json={"api_key": "sk-ant-made-up-test-key-0000a1b2"}, headers=ben)
    with psycopg.connect() as conn:
        conn.execute(
            "INSERT INTO research_watchlist (user_id, name, description, llm_model)"
            " VALUES ('ben', 'Bens', 'x', 'claude-sonnet-5-6')"
        )
    bens = add_paper(user="ben").json()
    with db.connect() as conn:
        first_two = checks.next_pending(conn, 2)
    assert ana.get(f"/research-papers/{bens['id']}/checks", headers=ben).json()[0]["id"] in map(str, first_two)


def test_waking_the_worker_runs_what_is_waiting(ana, add_idea, add_paper, llm, monkeypatch):
    add_idea()
    add_paper()
    monkeypatch.setattr(worker, "_running", False)
    worker.wake()
    worker.wake()
    give_up_at = time.monotonic() + 20
    while (worker._running or statuses() != ["DONE"]) and time.monotonic() < give_up_at:
        time.sleep(0.05)
    assert (statuses(), worker._running, len(llm.calls)) == (["DONE"], False, 1)

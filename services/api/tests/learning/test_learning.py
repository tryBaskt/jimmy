"""The daily review, and what Jimmy knows after it."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import boto3
import psycopg
import pytest

from api.agent import worker as agent
from api.agent.tools import Toolbox
from api.learning import profile, worker
from api.learning.profile import Evidence, Finding
from api.search import worker as search_worker
from jimmy_common.plugins.tools import Call


@pytest.fixture
def learn(run_queue, llm):
    """Runs the daily review an hour later. `decide` gets what's new, and gives the model's changes."""

    def run(decide=lambda new: [], only=None):
        with psycopg.connect() as conn:
            for table in ("events", "exchanges", "passages"):
                conn.execute(f"UPDATE {table} SET created_at = created_at - interval '1 hour'")
            conn.execute("UPDATE user_reviews SET reviewed_until = reviewed_until - interval '1 hour'")
        llm.answer = lambda body: {"changes": decide(sent(body)["new"])}
        url = boto3.client("sqs").get_queue_url(QueueName="USER_REVIEWS")["QueueUrl"]
        boto3.client("sqs").send_message(QueueUrl=url, MessageBody='{"daily": true}')
        return run_queue(worker.handler, "USER_REVIEWS", only) - 1  # without the daily one

    return run


def sent(body):
    text = body["messages"][0]["content"]
    return {
        name: json.loads(text.split(f"<{name}>")[1].split(f"</{name}>")[0])
        for name in ("findings", "removed_by_the_user", "new")
    }


def change(action, new, finding="", finding_id=""):
    return {"action": action, "finding_id": finding_id, "finding": finding, "evidence_ids": [one["id"] for one in new]}


def known(client):
    return client.get("/user-profile/findings").json()


def test_learns_from_what_the_user_does_and_writes(ana, add_paper, add_idea, run_queue, learn, llm):
    paper = add_paper("Copper outlook", "Smelters are closing.").json()
    idea = add_idea()
    ana.post("/events", json={"action": "PAPER_OPENED", "item_id": paper["id"]})
    run_queue(search_worker.handler, "SEARCH_ITEMS")
    seen = []

    def decide(new):
        seen.extend(new)
        return [change("ADD", new, "Interested in copper")]

    assert learn(decide) == 1
    assert {one["what"] for one in seen} == {"uploaded paper", "added idea", "opened paper", "watchlist idea"}
    opened = next(one for one in seen if one["what"] == "opened paper")
    assert (opened["name"], "Copper outlook" in opened["from_its_start"]) == ("Copper outlook", True)
    assert next(one for one in seen if one["what"] == "watchlist idea")["name"] == idea["name"]
    [finding] = known(ana)
    assert finding["finding"] == "Interested in copper"
    assert {"what": "opened paper", "count": 1} in finding["seen_in"]
    assert llm.calls[-1][2]["model"] == "claude-opus-5-6"


def test_only_reviews_users_with_something_new(ana, add_idea, learn, llm):
    assert (learn(), llm.calls) == (0, [])
    add_idea()
    assert (learn(), len(llm.calls)) == (1, 1)
    assert (learn(), len(llm.calls)) == (0, 1)


def test_the_newest_things_wait_until_the_next_review(ana, add_idea, run_queue, llm):
    add_idea()
    url = boto3.client("sqs").get_queue_url(QueueName="USER_REVIEWS")["QueueUrl"]
    boto3.client("sqs").send_message(QueueUrl=url, MessageBody='{"daily": true}')
    assert (run_queue(worker.handler, "USER_REVIEWS"), llm.calls) == (1, [])


def test_reads_questions_but_not_ones_in_deleted_chats(ana, learn, llm, monkeypatch):
    monkeypatch.setattr("api.sockets.send", lambda *_: None)
    llm.answer = {"answer": "It's short.", "sources": []}
    chats = [ana.post("/chats", json={"question": q}).json()["chat_id"] for q in ("Is copper cheap?", "Secret?")]
    while agent.take_one(boto3.client("sqs"), wait_seconds=0):
        pass
    ana.delete(f"/chats/{chats[1]}")
    seen = []
    learn(lambda new: seen.extend(new) or [change("ADD", new, "Checks valuation first")])
    [question] = seen
    assert (question["text"], question["jimmy_answered"]) == ("Is copper cheap?", "It's short.")
    assert known(ana)[0]["seen_in"] == [{"what": "question", "count": 1}]


def test_changes_without_real_evidence_are_left_out(ana, add_idea, learn):
    add_idea()
    fake = [{"id": "e99"}]
    learn(
        lambda new: [
            change("ADD", fake, "Made up"),
            change("ADD", [], "No evidence"),
            change("STRENGTHEN", new, "No such finding", str(uuid4())),
            change("ADD", new, "Interested in copper"),
            change("ADD", new, "interested in copper"),
        ]
    )
    assert [finding["finding"] for finding in known(ana)] == ["Interested in copper"]


def test_findings_are_strengthened_weakened_and_dropped(ana, add_idea, learn):
    add_idea("One")
    learn(lambda new: [change("ADD", new, "Likes copper"), change("ADD", new, "Likes gold")])
    ids = {finding["finding"]: finding["id"] for finding in known(ana)}
    add_idea("Two")
    learn(
        lambda new: [
            change("STRENGTHEN", new, "Likes copper and grids", ids["Likes copper"]),
            change("DROP", new, finding_id=ids["Likes gold"]),
        ]
    )
    [finding] = known(ana)
    assert (finding["finding"], finding["seen_in"]) == ("Likes copper and grids", [{"what": "added idea", "count": 2}])
    for name in ("Three", "Four"):
        add_idea(name)
        learn(lambda new: [change("WEAKEN", new, finding_id=ids["Likes copper"])])
    assert known(ana) == []


def test_a_removed_finding_is_not_learned_again_from_the_same_evidence(ana, add_idea, learn, llm, monkeypatch):
    add_idea()
    learn(lambda new: [change("ADD", new, "Likes copper")])
    [finding] = known(ana)
    assert ana.delete(f"/user-profile/findings/{finding['id']}", headers={"x-user-id": "ben"}).status_code == 404
    assert ana.delete(f"/user-profile/findings/{finding['id']}").status_code == 204
    assert ana.delete(f"/user-profile/findings/{finding['id']}").status_code == 404
    assert known(ana) == []
    with psycopg.connect() as conn:  # as if the same things were new again
        conn.execute("DELETE FROM user_reviews")
    again = lambda new: [change("ADD", new, "Likes copper", finding["id"])]
    learn(again)
    assert known(ana) == []
    assert sent(llm.calls[-1][2])["removed_by_the_user"] == [{"id": finding["id"], "finding": "Likes copper"}]
    add_idea("Another")
    learn(again)
    assert len(known(ana)) == 1


def test_a_finding_removed_during_a_review_stays_removed(ana, add_idea, learn):
    add_idea("One")
    learn(lambda new: [change("ADD", new, "Likes copper")])
    [finding] = known(ana)
    add_idea("Two")

    def decide(new):
        ana.delete(f"/user-profile/findings/{finding['id']}")
        return [change("STRENGTHEN", new, finding_id=finding["id"]), change("ADD", new, "Likes gold")]

    learn(decide)
    assert [one["finding"] for one in known(ana)] == ["Likes gold"]


def test_changes_are_made_again_if_the_profile_changed_meanwhile(client):
    profile.change("ana", lambda current: current.findings.append(make("First", 0)))
    tries = []

    def add(current):
        tries.append(len(current.findings))
        if len(tries) == 1:
            profile.change("ana", lambda newer: newer.findings.append(make("Second", 0)))
        current.findings.append(make("Third", 0))

    profile.change("ana", add)
    assert tries == [1, 2]
    assert {finding.finding for finding in profile.load("ana").findings} == {"First", "Second", "Third"}


def make(text, *days_ago):
    today = datetime.now(UTC).date()
    evidence = [
        Evidence(what="note", key=f"note {n}", date=today - timedelta(days), text="") for n, days in enumerate(days_ago)
    ]
    return Finding(finding=text, evidence=evidence)


@pytest.mark.parametrize(
    "days_ago, confidence",
    [([1], "LOW"), ([1, 5], "MEDIUM"), ([1, 2, 3, 4], "HIGH"), ([400], None), ([400, 400, 400], "LOW")],
)
def test_code_sets_the_confidence_and_findings_fade(days_ago, confidence):
    assert make("Likes copper", *days_ago).confidence() == confidence


def test_the_same_note_counts_once():
    finding = make("Likes copper", 1)
    finding.add(make("", 0).evidence)
    assert finding.seen_in() == {"note": 1}


@pytest.mark.parametrize("status, tries", [(401, 1), (529, 3)])
def test_a_review_that_fails_starts_from_the_same_place_the_next_day(ana, add_idea, learn, llm, status, tries):
    add_idea()
    llm.status, llm.error = status, {"type": "overloaded_error" if status == 529 else "authentication_error"}
    assert learn() == tries
    llm.status = 200
    learn(lambda new: [change("ADD", new, "Likes copper")])
    assert len(known(ana)) == 1


def test_users_without_a_key_are_not_reviewed(client, add_idea, learn, llm):
    add_idea()
    client.delete("/plugins/anthropic/key")
    assert learn() == 1
    assert llm.calls == []


def test_a_removed_idea_still_has_its_name(ana, add_idea, learn):
    idea = add_idea()
    ana.delete(f"/watchlist/{idea['id']}")
    seen = []
    learn(lambda new: seen.extend(new) or [])
    assert next(one for one in seen if one["what"] == "removed idea")["name"] == idea["name"]


def test_jimmy_can_read_what_it_knows(client):
    profile.change("ana", lambda current: current.findings.append(make("Checks valuation first", 1, 2)))
    toolbox = Toolbox("ana")
    [result] = toolbox.run([Call("get_user_profile", {})])
    [found] = json.loads(result)
    assert (found["finding"], found["confidence"], found["seen_in"]) == (
        "Checks valuation first",
        "MEDIUM",
        {"note": 2},
    )
    source = toolbox.cite(1, "Checks valuation first")
    assert (source.type, source.name) == ("USER_PROFILE", "Checks valuation first")
    assert Toolbox("ben").run([Call("get_user_profile", {})]) == ["Nothing was found."]

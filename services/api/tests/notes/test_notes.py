"""Notes, from writing to the agent's comments."""

import json
import time
from uuid import uuid4

import boto3
import psycopg
import pytest
from botocore.exceptions import ClientError

from api import sockets
from api.notes import agent, storage

NOTE = ["Rates", "What is free cash flow?", "Q3 has 90 days.", ""]


def verdict(paragraph, kind="NONE", **changes):
    empty = {"reason": "Because.", "finished": True, "comment": "", "edits": [], "passage": ""}
    return {"paragraph": paragraph, "kind": kind} | empty | changes


def answer(*verdicts, papers=()):
    return {"papers_to_read": list(papers), "verdicts": list(verdicts)}


@pytest.fixture
def pages(monkeypatch):
    """What each open page was sent. Put a connection in `gone` to close it without telling the service."""
    sent = {}

    def post(endpoint, connection_id, data):
        if connection_id in post.gone:
            raise ClientError({"Error": {"Code": "GoneException", "Message": ""}}, "PostToConnection")
        sent.setdefault(connection_id, []).append(json.loads(data))

    post.gone, post.sent = set(), sent
    monkeypatch.setattr(sockets, "_post", post)
    return post


@pytest.fixture
def connect(ana, pages):
    def open_page(connection_id="page", user="ana"):
        socket_pass = ana.post("/notes/socket-pass", headers={"x-user-id": user}).json()["socket_pass"]
        body = {"connection_id": connection_id, "socket_pass": socket_pass, "endpoint": "https://x/live"}
        return body, ana.post("/sockets", json=body).status_code

    return open_page


@pytest.fixture
def note(ana):
    return ana.post("/notes", json={"name": "Ideas"}).json()["id"]


def read(client, note, paragraphs=NOTE, new=(0, 1, 2)):
    response = client.post(f"/notes/{note}/read", json={"paragraphs": paragraphs, "new": list(new)})
    assert response.status_code == 202
    give_up_at = time.monotonic() + 10
    while agent._running:
        assert time.monotonic() < give_up_at
        time.sleep(0.01)
    return client.get(f"/notes/{note}").json()["comments"]


def asked(llm, call=-1):
    parts = llm.calls[call][2]["messages"][0]["content"].split("\n\n")
    return {part.split("\n")[0][1:-1]: json.loads(part.split("\n")[1]) for part in parts}


def test_saves_renames_and_lists_notes(ana, note):
    details = ana.get(f"/notes/{note}").json()
    assert (details["name"], details["url"]) == ("Ideas", None)
    assert (details["agent_available"], details["agent_reading"]) == (True, False)

    link = ana.post(f"/notes/{note}/save-link").json()
    assert link["fields"]["key"] == f"notes/ana/{note}.docx"
    assert link["fields"]["Content-Type"] == storage.WORD
    boto3.client("s3").put_object(Bucket="notes", Key=link["fields"]["key"], Body=b"word")
    assert ana.post(f"/notes/{note}/saved").status_code == 204
    assert ana.put(f"/notes/{note}", json={"name": " Rates "}).status_code == 204

    assert f"notes/ana/{note}.docx" in ana.get(f"/notes/{note}").json()["url"]
    ana.post("/notes", json={"name": "Newer"})
    assert [n["name"] for n in ana.get("/notes").json()] == ["Newer", "Rates"]


def test_notes_are_private(ana, note):
    ben = {"x-user-id": "ben"}
    assert ana.get("/notes", headers=ben).json() == []
    for method, path, body in [
        ("GET", "", None),
        ("PUT", "", {"name": "Mine"}),
        ("POST", "/save-link", None),
        ("POST", "/saved", None),
        ("POST", "/read", {"paragraphs": ["Hi"], "new": [0]}),
        ("PUT", f"/comments/{uuid4()}", {"status": "ACCEPTED"}),
    ]:
        assert ana.request(method, f"/notes/{note}{path}", json=body, headers=ben).status_code == 404


def test_comments_on_what_is_new(ana, note, llm, connect, pages):
    connect()
    llm.answer = answer(
        verdict(1),
        verdict(2, "QUESTION", comment="Cash from operations, minus capital spending."),
        verdict(3, "MISTAKE", comment="Q3 has 92 days.", edits=[{"paragraph": 3, "new_text": "Q3 has 92 days."}]),
    )
    question, mistake = read(ana, note)
    assert (question["paragraph"], question["kind"]) == ("What is free cash flow?", "QUESTION")
    assert (question["edits"], question["passage"]) == ([], None)
    assert mistake["edits"] == [{"old_text": "Q3 has 90 days.", "new_text": "Q3 has 92 days."}]

    [(_, headers, body)] = llm.calls
    assert body["model"] == "claude-haiku-5-5"
    assert headers["authorization"] == "Bearer sk-ant-made-up-test-key-0000a1b2"
    assert [p["new"] for p in asked(llm)["document"]] == [True, True, True]  # the empty one is left out
    assert pages.sent["page"] == [{"note_id": note, "problem": None}]
    with psycopg.connect() as conn:
        [versions] = conn.execute("SELECT prompt_versions FROM note_comments LIMIT 1").fetchone()
    assert versions == {"comment_on_new_paragraphs": 1}


def test_ignores_what_it_should_not_say(ana, note, llm):
    llm.answer = answer(
        verdict(1, "MISTAKE", comment="Not a new paragraph."),
        verdict(2, "QUESTION", comment="Unfinished.", finished=False),
        verdict(3, "QUESTION", comment="Yes.", passage="Not asked for.", edits=[{"paragraph": 3, "new_text": "x"}]),
        verdict(9, "QUESTION", comment="No such paragraph."),
    )
    [comment] = read(ana, note, new=(1, 2))
    assert (comment["comment"], comment["edits"], comment["passage"]) == ("Yes.", [], None)


def test_edits_must_change_a_paragraph_that_is_there(ana, note, llm):
    edits = [
        {"paragraph": 1, "new_text": ""},
        {"paragraph": 3, "new_text": "Q3 has 90 days."},
        {"paragraph": 4, "new_text": "It was empty."},
        {"paragraph": 9, "new_text": "x"},
    ]
    llm.answer = answer(verdict(2, "CHANGE", comment="Removes the heading.", edits=edits))
    [comment] = read(ana, note, new=(1,))
    assert comment["edits"] == [{"old_text": "Rates", "new_text": ""}]


def test_writes_a_passage_when_asked(ana, note, llm):
    llm.answer = answer(verdict(1, "REQUEST", comment="Drafted the risks.", passage="Rates rise.\n\nGrowth slows.\n"))
    [comment] = read(ana, note, ["List the risks"], [0])
    assert comment["passage"] == "Rates rise.\nGrowth slows."


def test_knows_the_portfolios_and_watchlist_and_opens_papers(ana, note, llm, add_idea, add_paper):
    add_idea()
    add_paper()
    ana.post("/portfolios", json={"name": "Long-term"})
    llm.calls.clear()
    llm.answer = lambda body: (
        answer(verdict(1, "QUESTION", comment="It sees a deficit."))
        if '"papers_read"' not in body["messages"][0]["content"] and "refined" in str(body["messages"])
        else answer(papers=[1, 7])
    )
    read(ana, note, ["What does the copper paper say?"], [0])
    first, second = asked(llm, 0), asked(llm, 1)
    assert first["portfolios"] == [{"name": "Long-term"}]
    assert first["watchlist"][0]["name"] == "Copper shortage"
    assert first["papers_read"] == []
    [paper] = second["papers_read"]
    assert paper["name"] == first["papers"][0]["name"]
    assert paper["text"]


def test_comments_go_when_their_paragraph_does(ana, note, llm):
    llm.answer = answer(verdict(2, "QUESTION", comment="Cash."))
    assert len(read(ana, note, new=(1,))) == 1
    llm.calls.clear()
    assert read(ana, note, ["Rates"], []) == []
    assert llm.calls == []


def test_judging_a_paragraph_again_replaces_its_comment(ana, note, llm):
    llm.answer = answer(verdict(2, "QUESTION", comment="First."))
    read(ana, note, new=(1,))
    llm.answer = answer(verdict(2, "QUESTION", comment="Second."))
    assert [c["comment"] for c in read(ana, note, new=(1,))] == ["Second."]
    llm.answer = answer(verdict(2))
    assert read(ana, note, new=(1,)) == []


@pytest.mark.parametrize("status", ["ACCEPTED", "DISMISSED"])
def test_an_answered_comment_is_gone(ana, note, llm, status):
    llm.answer = answer(verdict(2, "QUESTION", comment="Cash."))
    [comment] = read(ana, note, new=(1,))
    path = f"/notes/{note}/comments/{comment['id']}"
    assert ana.put(path, json={"status": status}).status_code == 204
    assert ana.put(path, json={"status": status}).status_code == 404
    assert ana.get(f"/notes/{note}").json()["comments"] == []


def test_says_what_went_wrong(ana, note, llm, connect, pages):
    connect()
    llm.status, llm.error = 401, {"type": "authentication_error", "message": "invalid x-api-key"}
    assert read(ana, note) == []
    assert pages.sent["page"][-1]["problem"] == "The provider rejected your saved key."


def test_without_an_anthropic_key_the_agent_is_off(client, llm):
    note = client.post("/notes", json={"name": "Ideas"}).json()["id"]
    assert client.get(f"/notes/{note}").json()["agent_available"] is False
    assert read(client, note) == []
    assert llm.calls == []


def test_long_notes_are_cut_to_what_is_near(ana, note, llm, monkeypatch):
    monkeypatch.setattr("api.notes.judge.MAX_NOTE_CHARS", 25)
    llm.answer = answer()
    read(ana, note, [f"Paragraph {n}" for n in range(9)], [4])
    assert [p["paragraph"] for p in asked(llm)["document"]] == [4, 5]


def test_a_pass_opens_one_connection(ana, connect):
    body, status = connect()
    assert status == 204
    assert ana.post("/sockets", json=body | {"connection_id": "other"}).status_code == 403
    assert ana.post("/sockets", json=body | {"socket_pass": ""}).status_code == 403


def test_an_old_pass_does_not_work(ana):
    socket_pass = ana.post("/notes/socket-pass").json()["socket_pass"]
    with psycopg.connect() as conn:
        conn.execute("UPDATE socket_passes SET expires_at = now() - interval '1 second'")
    body = {"connection_id": "page", "socket_pass": socket_pass, "endpoint": "https://x/live"}
    assert ana.post("/sockets", json=body).status_code == 403


def test_messages_only_reach_the_users_open_pages(ana, connect, pages):
    for connection, user in [("one", "ana"), ("two", "ana"), ("closed", "ana"), ("gone", "ana"), ("ben", "ben")]:
        connect(connection, user)
    ana.post("/sockets/closed", json={"connection_id": "closed"})
    pages.gone.add("gone")
    sockets.send("ana", {"hello": 1})
    assert pages.sent == {"one": [{"hello": 1}], "two": [{"hello": 1}]}
    with psycopg.connect() as conn:
        left = conn.execute("SELECT connection_id FROM sockets ORDER BY 1").fetchall()
    assert left == [("ben",), ("one",), ("two",)]

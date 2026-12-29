"""Notes, from writing to the agent's comments."""

import json
import time
from uuid import uuid4

import boto3
import psycopg
import pytest
from botocore.exceptions import ClientError

from api import sockets
from api.agent import worker
from api.notes import agent, storage

NOTE = ["Rates", "What is free cash flow?", "Q3 has 90 days.", ""]


def thought(paragraph, quote="", **changes):
    yes = {"reason": "Because.", "finished": True, "could_use_a_response": True}
    return {"paragraph": paragraph, "quote": quote} | yes | changes


def edit(paragraph, old_text, new_text):
    return {"paragraph": paragraph, "old_text": old_text, "new_text": new_text}


def found(*thoughts):
    return {"thoughts": list(thoughts)}


def response(comment="Cash.", passage="", edits=()):
    return {"answer": comment, "passage": passage, "edits": list(edits), "sources": []}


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


@pytest.fixture
def ask(ana, note, llm):
    """Has Haiku pick these words in the first paragraph, and Jimmy respond. Gives the note's comments."""

    def ask(quote, reply=None, paragraphs=None):
        llm.answer = found(thought(1, quote))
        read(ana, note, paragraphs or [quote], [0])
        llm.answer = reply or response()
        run_jimmy()
        return ana.get(f"/notes/{note}").json()["comments"]

    return ask


def run_jimmy():
    ran = 0
    while worker.take_one(boto3.client("sqs"), wait_seconds=0):
        ran += 1
    return ran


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


def test_hands_what_is_new_to_jimmy(ana, note, llm, connect, pages):
    connect()
    llm.answer = found(thought(2), thought(3, "Q3 has 90 days."))
    question, mistake = read(ana, note)
    assert (question["paragraph"], question["quote"]) == ("What is free cash flow?", "What is free cash flow?")
    for comment in (question, mistake):
        assert (comment["comment"], comment["edits"], comment["passage"]) == ("", [], None)
        assert (comment["answering"], comment["problem"]) == (True, None)

    [(_, headers, body)] = llm.calls
    assert body["model"] == "claude-haiku-5-5"
    assert headers["authorization"] == "Bearer sk-ant-made-up-test-key-0000a1b2"
    assert [p["new"] for p in asked(llm)["document"]] == [True, True, True]  # the empty one is left out
    assert pages.sent["page"] == [{"note_id": note, "problem": None}]
    with psycopg.connect() as conn:
        [versions] = conn.execute("SELECT prompt_versions FROM note_comments LIMIT 1").fetchone()
    assert versions == {"find_thoughts_in_note": 1}


def test_only_hands_over_finished_thoughts_that_could_use_a_response(ana, note, llm):
    llm.answer = found(
        thought(1),  # not a new paragraph
        thought(2, finished=False),
        thought(3, "90 days", could_use_a_response=False),
        thought(3, "Q3"),
        thought(9),  # no such paragraph
    )
    assert [c["quote"] for c in read(ana, note, new=(1, 2))] == ["Q3"]
    assert run_jimmy() == 1


def test_jimmy_responds(ana, note, llm, connect, pages):
    connect()
    llm.answer = found(thought(2))
    [waiting] = read(ana, note, new=(1,))
    llm.answer = response("Cash left after investing.")
    assert run_jimmy() == 1
    [answered] = ana.get(f"/notes/{note}").json()["comments"]
    assert (answered["id"], answered["comment"]) == (waiting["id"], "Cash left after investing.")
    assert (answered["passage"], answered["edits"], answered["answering"]) == (None, [], False)
    assert pages.sent["page"][0] == {"note_id": note, "problem": None}
    assert pages.sent["page"][1]["note_id"] == note and "problem" not in pages.sent["page"][1]

    body = llm.calls[-1][2]
    assert body["model"] == "claude-opus-5-6"
    assert "comment of at most 60 words" in body["system"][0]["text"]
    sent = json.loads(body["messages"][-1]["content"])
    assert (sent["question"], sent["about_the_user"]["asked_from"]) == ("What is free cash flow?", "A note")
    paragraphs = [{"paragraph": n, "text": text} for n, text in enumerate(NOTE[:3], 1)]
    assert sent["note"] == {"name": "Ideas", "paragraphs": paragraphs, "written_in": 2}
    with psycopg.connect() as conn:
        [model, versions] = conn.execute("SELECT llm_model, prompt_versions FROM note_comments").fetchone()
    assert (model, versions["respond_in_note"]) == ("claude-opus-5-6", 1)


def test_jimmy_suggests_edits(ask, exchanges):
    [comment] = ask("Q3 has 90 days.", response("Q3 has 92 days.", edits=[edit(1, "90", "92")]))
    assert comment["edits"] == [{"paragraph": "Q3 has 90 days.", "old_text": "90", "new_text": "92"}]
    assert exchanges()[-1]["answer"] == 'Q3 has 92 days.\n\nI suggested changing "90" to "92".'


def test_edits_must_change_a_paragraph_that_is_there(ask):
    edits = [
        edit(1, "", ""),
        edit(3, "90", "90"),
        edit(3, "91", "92"),
        edit(4, "", "It was empty."),
        edit(9, "", "x"),
    ]
    [comment] = ask("Rates", response("Removes the heading.", edits=edits), NOTE)
    assert comment["edits"] == [{"paragraph": "Rates", "old_text": "Rates", "new_text": ""}]


def test_edits_stay_when_more_is_written_in_their_paragraph(ana, note, llm):
    llm.answer = found(thought(1, "Q3 has 90 days."))
    read(ana, note, ["Q3 has 90 days."], [0])
    llm.answer = found(thought(1, "Q3 has 90 days."))
    longer = "Q3 has 90 days. I think"
    read(ana, note, [longer], [0])  # while Jimmy works on it
    llm.answer = response("It has 92.", edits=[edit(1, "90", "92")])
    assert run_jimmy() == 1
    longest = f"{longer} it falls."
    for text in (longer, longest):
        [comment] = read(ana, note, [text], [])
        assert comment["edits"] == [{"paragraph": text, "old_text": "90", "new_text": "92"}]
    assert read(ana, note, ["Q3 has 92 days."], []) == []


def test_jimmy_can_say_nothing(ana, note, ask, llm, exchanges):
    assert ask("Q3 has 92 days.", response("")) == []
    assert exchanges()[-1]["status"] == "FAILED"
    # Writing more doesn't ask again
    llm.answer = found(thought(1, "Q3 has 92 days."))
    assert read(ana, note, ["Q3 has 92 days. It ends in September."], [0]) == []
    assert run_jimmy() == 0
    # It's not in the chat
    ask("What is ROIC?")
    assert len(llm.calls[-1][2]["messages"]) == 1


def test_a_note_shows_the_answer_while_it_is_written(ana, note, llm, connect, pages, monkeypatch):
    connect()
    llm.answer = found(thought(2))
    [comment] = read(ana, note, new=(1,))
    monkeypatch.setattr("api.agent.live.SEND_SECONDS", 0.01)
    llm.pause = 0.03
    llm.answer = response("Drafted the risks.", "Rates rise and growth slows.")
    run_jimmy()
    live = [message for message in pages.sent["page"] if "comment_id" in message]
    assert {message["comment_id"] for message in live} == {comment["id"]}
    assert any(message["answer"] and not message["passage"] for message in live)
    assert any(message["passage"] and message["passage"] != "Rates rise and growth slows." for message in live)


def test_jimmy_writes_a_passage_when_asked(ask, exchanges):
    [comment] = ask("List the risks", response("Drafted the risks.", "Rates rise.\n\n Growth slows.\n"))
    assert (comment["comment"], comment["passage"]) == ("Drafted the risks.", "Rates rise.\nGrowth slows.")
    assert exchanges()[-1]["answer"] == "Drafted the risks.\n\nRates rise.\nGrowth slows."


def test_questions_in_a_note_are_a_chat_that_is_not_listed(ana, note, ask, llm):
    ask("What is free cash flow?")
    ana.put(f"/notes/{note}", json={"name": "Cash"})
    ask("And last year?")
    messages = llm.calls[-1][2]["messages"]
    assert [m["content"] for m in messages[:2]] == ["What is free cash flow?", "Cash."]
    assert ana.get("/chats").json() == []
    with psycopg.connect() as conn:
        chats = conn.execute("SELECT name, note_id::text FROM chats").fetchall()
        waiting = conn.execute("SELECT count(*) FROM items WHERE type = 'CHAT'").fetchone()
    assert (chats, waiting) == ([("Cash", note)], (1,))


def test_more_words_in_a_paragraph_do_not_ask_again(ana, note, ask, llm):
    [first] = ask("What is FCF?")
    longer = "What is FCF? I think it falls."
    llm.answer = found(thought(1, "What is FCF?"))
    [same] = read(ana, note, [longer], [0])
    assert (same["id"], same["paragraph"], same["comment"]) == (first["id"], longer, "Cash.")
    assert run_jimmy() == 0
    [changed] = ask("What is ROIC?")
    assert changed["id"] != first["id"]


@pytest.mark.parametrize("dismiss", [True, False])
def test_a_question_that_is_gone_is_not_answered(ana, note, llm, dismiss, exchanges):
    llm.answer = found(thought(2))
    [comment] = read(ana, note, new=(1,))
    if dismiss:
        ana.put(f"/notes/{note}/comments/{comment['id']}", json={"status": "DISMISSED"})
    else:
        read(ana, note, ["Rates"], [])
    llm.calls.clear()
    assert run_jimmy() == 1
    assert (llm.calls, ana.get(f"/notes/{note}").json()["comments"]) == ([], [])
    assert exchanges()[-1]["status"] == "FAILED"


def test_says_why_jimmy_did_not_answer_and_asks_again_with_the_next_change(ana, note, llm, connect, pages):
    connect()
    llm.answer = found(thought(1, "Why?"))
    read(ana, note, ["Why?"], [0])
    llm.status, llm.error = 401, {"type": "authentication_error", "message": ""}
    run_jimmy()
    [comment] = ana.get(f"/notes/{note}").json()["comments"]
    assert (comment["answering"], comment["problem"]) == (False, "The provider rejected your saved key.")
    assert pages.sent["page"][-1]["note_id"] == note
    llm.status = 200
    [again] = read(ana, note, ["Why? Tell me."], [0])
    assert (again["answering"], again["problem"]) == (True, None)


def test_knows_the_portfolios_watchlist_and_paper_names(ana, note, llm, add_idea, add_paper):
    add_idea()
    add_paper()
    ana.post("/portfolios", json={"name": "Long-term"})
    llm.answer = found()
    read(ana, note, ["The copper paper sees a surplus."], [0])
    known = asked(llm)
    assert known["portfolios"] == [{"name": "Long-term"}]
    assert known["watchlist"][0]["name"] == "Copper shortage"
    assert known["papers"] == ["Copper outlook"]


def test_comments_go_when_their_paragraph_does(ana, note, llm):
    llm.answer = found(thought(2))
    assert len(read(ana, note, new=(1,))) == 1
    llm.calls.clear()
    assert read(ana, note, ["Rates"], []) == []
    assert llm.calls == []


def test_a_thought_that_no_longer_needs_a_response_loses_its_comment(ana, note, ask, llm):
    ask("What is FCF?")
    llm.answer = found()
    assert read(ana, note, ["What is FCF? It's cash after investing."], [0]) == []


MIXED = "Is SaaS in my papers? Q3 has 90 days. It ends in October. I think it falls."


@pytest.fixture
def comment_on_mixed(ana, note, llm):
    """Gives each of these a comment, in order: the words it's about, and an edit."""

    def comment(*about):
        llm.answer = found(*(thought(1, quote) for quote, _ in about))
        read(ana, note, [MIXED], [0])
        edits = {quote: edits for quote, edits in about}
        llm.answer = lambda body: response("Yes.", edits=edits[json.loads(body["messages"][-1]["content"])["question"]])
        assert run_jimmy() == len(about)
        return ana.get(f"/notes/{note}").json()["comments"]

    return comment


SEVERAL = [
    ("Is SaaS in my papers?", []),
    ("Q3 has 90 days.", [edit(1, "90 days", "92 days")]),
    ("It ends in October.", [edit(1, "October", "September")]),
]


def test_several_comments_on_one_paragraph(comment_on_mixed):
    comments = comment_on_mixed(*SEVERAL)
    assert [c["quote"] for c in comments] == [quote for quote, _ in SEVERAL]
    assert {c["paragraph"] for c in comments} == {MIXED}


def test_a_quote_that_is_not_there_means_the_whole_paragraph(ana, note, llm):
    llm.answer = found(thought(3, "ninety days"))
    assert [c["quote"] for c in read(ana, note, new=(2,))] == ["Q3 has 90 days."]


def test_accepting_one_keeps_the_others_on_that_paragraph(ana, note, comment_on_mixed):
    _, days, _ = comment_on_mixed(*SEVERAL)
    ana.put(f"/notes/{note}/comments/{days['id']}", json={"status": "ACCEPTED"})
    now = MIXED.replace("90 days", "92 days")
    question, month = read(ana, note, [now], [])
    assert (question["paragraph"], question["quote"]) == (now, "Is SaaS in my papers?")
    assert month["edits"] == [{"paragraph": now, "old_text": "October", "new_text": "September"}]


def test_accepting_one_removes_those_about_words_that_are_gone(ana, note, comment_on_mixed):
    _, shorter = comment_on_mixed(SEVERAL[1], ("I think it falls.", [edit(1, "Q3 has 90 days.", "")]))
    assert shorter["edits"][0]["old_text"] == "Q3 has 90 days. "  # so that no double space stays
    ana.put(f"/notes/{note}/comments/{shorter['id']}", json={"status": "ACCEPTED"})
    assert ana.get(f"/notes/{note}").json()["comments"] == []


def test_comments_from_before_quotes_still_work(ana, note):
    with psycopg.connect() as conn:
        conn.execute(
            """
            INSERT INTO note_comments (note_id, paragraph, kind, comment, edits, llm_model, prompt_versions)
            VALUES (%s, 'Q3 has 90 days.', 'MISTAKE', '92.',
                    '[{"old_text": "Q3 has 90 days.", "new_text": "Q3 has 92 days."}]', 'm', '{}')
            """,
            (note,),
        )
    [comment] = ana.get(f"/notes/{note}").json()["comments"]
    assert comment["quote"] == comment["edits"][0]["paragraph"] == "Q3 has 90 days."


@pytest.mark.parametrize("status", ["ACCEPTED", "DISMISSED"])
def test_an_answered_comment_is_gone(ana, note, ask, status, exchanges):
    [comment] = ask("What is free cash flow?")
    path = f"/notes/{note}/comments/{comment['id']}"
    assert ana.put(path, json={"status": status}).status_code == 204
    assert ana.put(path, json={"status": status}).status_code == 404
    assert ana.get(f"/notes/{note}").json()["comments"] == []
    spotted, answered = exchanges()
    assert (spotted["feature"], spotted["outcome"]) == ("NOTES", {})
    assert (answered["feature"], answered["outcome"]) == ("JIMMY", {comment["id"]: status})
    with psycopg.connect() as conn:
        event = conn.execute("SELECT item_id::text, details FROM events WHERE action = %s", (f"COMMENT_{status}",))
        assert event.fetchall() == [
            (note, {"comment_id": comment["id"], "quote": comment["quote"], "comment": comment["comment"]})
        ]


def test_says_what_went_wrong(ana, note, llm, connect, pages):
    connect()
    llm.status, llm.error = 401, {"type": "authentication_error", "message": "invalid x-api-key"}
    assert read(ana, note) == []
    assert pages.sent["page"][-1]["problem"] == "The provider rejected your saved key."


def test_runs_on_gpt_with_only_an_openai_key(client, provider, llm):
    client.put("/plugins/openai/key", json={"api_key": "sk-made-up-test-key-0000a1b2"})
    note = client.post("/notes", json={"name": "Ideas"}).json()["id"]
    assert client.get(f"/notes/{note}").json()["agent_available"] is True
    llm.answer = found(thought(3), thought(2))
    assert len(read(client, note)) == 2
    assert llm.calls[-1][2]["model"] == "gpt-6-luna"
    llm.answer = response()
    assert run_jimmy() == 2
    assert llm.calls[-1][2]["model"] == "gpt-6.2-sol"


def test_without_a_key_the_agent_is_off(client, llm):
    note = client.post("/notes", json={"name": "Ideas"}).json()["id"]
    assert client.get(f"/notes/{note}").json()["agent_available"] is False
    assert read(client, note) == []
    assert llm.calls == []


def test_long_notes_are_cut_to_what_is_near(ana, note, llm, monkeypatch):
    monkeypatch.setattr("api.notes.judge.MAX_NOTE_CHARS", 25)
    llm.answer = found()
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

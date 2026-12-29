"""Asking Jimmy, from the question to the answer."""

import json
from uuid import uuid4

import boto3
import psycopg
import pytest
from fastapi.testclient import TestClient

from api import sockets
from api.agent import live, main, tools, worker
from api.agent.tools import Toolbox
from api.chats import requests
from api.portfolios import profiles
from api.portfolios.traits import TRAITS
from api.search import worker as search_worker
from api.search.search import search
from jimmy_common import plugins
from jimmy_common.plugins import bigdata, finnhub
from jimmy_common.plugins.tools import Call


@pytest.fixture(autouse=True)
def told(monkeypatch):
    """What the user's open pages were sent."""
    sent = []
    monkeypatch.setattr(sockets, "send", lambda user_id, message: sent.append((user_id, message)))
    return sent


@pytest.fixture
def run_agent():
    def run():
        ran = 0
        while worker.take_one(boto3.client("sqs"), wait_seconds=0):
            ran += 1
        return ran

    return run


@pytest.fixture
def ask(ana, run_agent):
    """Asks a question, waits for the answer, and gives the chat."""

    def ask(question="What about copper?", chat=None):
        asked = ana.post(f"/chats/{chat}/questions" if chat else "/chats", json={"question": question})
        assert asked.status_code == 201
        run_agent()
        return ana.get(f"/chats/{asked.json()['chat_id']}").json()

    return ask


@pytest.fixture
def portfolio(ana):
    id = ana.post("/portfolios", json={"name": "Long-term"}).json()["id"]
    trait = {"status": "NEEDS_MORE", "finding": "", "confidence": "LOW", "evidence": [], "change": None}
    for month, weight in (("2026-01", 10), ("2026-02", 12.5)):
        profiles.save(
            portfolio_id=id,
            user_id="ana",
            upload_id=id,
            report_month=month,
            months_covered=1,
            llm_model="m",
            profile={
                "summary": "You like value.",
                "traits": dict.fromkeys(TRAITS, trait),
                "holdings": [{"symbol": "GLD", "name": "Gold fund", "weight_pct": weight, "about": {}}],
                "months": [{"month": month, "numbers": {"cash": f"{weight}%"}, "decisions": []}],
            },
        )
    return id


def reply(answer="It's short.", *sources):
    return {"answer": answer, "sources": [{"source": number, "quote": quote} for number, quote in sources]}


def steps(*replies):
    """Each time it's asked, the model gives the next one."""
    left = list(replies)
    return lambda body: left.pop(0)


def results(body):
    """What the tools gave the model last, in either provider's format."""
    if "messages" in body:
        return [block["content"] for block in body["messages"][-1]["content"]]
    return [item["output"] for item in body["input"] if item.get("type") == "function_call_output"]


def test_answers_with_what_it_finds(ask, llm, add_paper, run_queue, told):
    paper = add_paper("Copper outlook", "Smelters are closing in Chile.").json()
    run_queue(search_worker.handler, "SEARCH_ITEMS")
    llm.answer = steps(
        [("search", {"question": "copper"}), ("list_papers", {"name_contains": None, "start": None, "end": None})],
        reply("Supply is short.", (1, "Copper outlook"), (3, "")),
    )
    chat = ask()
    [question] = chat["questions"]
    assert (chat["name"], question["status"], question["answer"]) == ("What about copper?", "DONE", "Supply is short.")
    first, second = question["sources"]
    assert (first["type"], first["item_id"], first["name"]) == ("RESEARCH_PAPER", paper["id"], "Copper outlook")
    assert (first["quote"], second["name"], second["quote"]) == ("Copper outlook", "Your records in Jimmy", None)
    assert told == [("ana", {"chat_id": chat["id"]})]
    _, headers, body = llm.calls[-1]
    assert (body["model"], headers["authorization"]) == (
        "claude-opus-5-6",
        "Bearer sk-ant-made-up-test-key-0000a1b2",
    )
    assert paper["id"] in results(body)[1]
    # Its own thinking goes back to it unchanged
    assert body["messages"][-2]["content"][0] == {"type": "thinking", "thinking": "", "signature": "s"}


def test_gets_the_introduction_and_a_snapshot_of_the_user(ask, llm, add_idea, portfolio):
    add_idea()
    llm.answer = reply()
    ask()
    body = llm.calls[-1][2]
    [instructions] = body["system"]
    assert "at most 3 rounds" in instructions["text"] and "**Notes** (NOTE)" in instructions["text"]
    assert "{" not in instructions["text"]
    sent = json.loads(body["messages"][-1]["content"])
    user = sent["about_the_user"]
    assert sent["question"] == "What about copper?"
    assert user["how_many_they_have"] == {"RESEARCH_PAPER": 0, "NOTE": 0, "WATCHLIST": 1, "PORTFOLIO": 1, "CHAT": 1}
    assert user["portfolios"] == [{"id": portfolio, "name": "Long-term"}]
    assert user["connected_providers"] == ["Anthropic"]
    assert "Finnhub" in user["providers_not_connected"]


@pytest.mark.parametrize("plugin", ["anthropic", "openai"])
def test_answers_after_three_rounds_of_tools(client, provider, run_agent, llm, plugin):
    client.put(f"/plugins/{plugin}/key", json={"api_key": "sk-made-up-test-key-0000a1b2"})

    def answer(body):
        choice = body["tool_choice"]
        can_use_tools = (choice["type"] if isinstance(choice, dict) else choice) == "auto"
        return [("list_ideas", {}), ("list_notes", {"name_contains": None})] if can_use_tools else reply()

    llm.answer = answer
    chat = client.post("/chats", json={"question": "Hi"}).json()["chat_id"]
    assert run_agent() == 1
    [question] = client.get(f"/chats/{chat}").json()["questions"]
    assert (question["answer"], len(llm.calls)) == ("It's short.", 4)
    assert results(llm.calls[-1][2])[-2:] == ["Nothing was found."] * 2
    assert llm.calls[-1][2]["model"] == ("claude-opus-5-6" if plugin == "anthropic" else "gpt-6.2-sol")


def test_made_up_quotes_and_sources_are_left_out(ask, llm, add_idea):
    add_idea()
    llm.answer = steps(
        [("list_ideas", {})],
        reply("Yes.", (1, "copper  shortage is COMING"), (1, "Copper is cheap"), (2, ""), (0, "")),
    )
    [question] = ask()["questions"]
    assert [source["quote"] for source in question["sources"]] == ["copper shortage is COMING"]


def test_follow_up_questions_come_with_the_chat_so_far(ask, llm):
    llm.answer = reply("First answer.")
    chat = ask("First?")["id"]
    llm.answer = reply("Second answer.")
    questions = ask("Second?", chat)["questions"]
    assert [(q["question"], q["answer"]) for q in questions] == [
        ("First?", "First answer."),
        ("Second?", "Second answer."),
    ]
    messages = llm.calls[-1][2]["messages"]
    assert [m["content"] for m in messages[:2]] == ["First?", "First answer."]
    assert len(messages) == 3


@pytest.mark.parametrize("plugin", ["anthropic", "openai"])
def test_pages_see_the_steps_and_the_answer_while_it_works(client, provider, run_agent, llm, plugin, monkeypatch):
    client.put(f"/plugins/{plugin}/key", json={"api_key": "sk-made-up-test-key-0000a1b2"})
    asked = client.post("/chats", json={"question": "Hi"}).json()
    seen = []

    def post(endpoint, connection_id, data):
        status = client.get(f"/chats/{asked['chat_id']}").json()["questions"][0]["status"]
        seen.append((status, json.loads(data)))

    monkeypatch.setattr(sockets, "_post", post)
    monkeypatch.setattr(live, "SEND_SECONDS", 0.01)
    with psycopg.connect() as conn:
        conn.execute("INSERT INTO sockets (connection_id, user_id, endpoint) VALUES ('page', 'ana', 'x')")
    llm.pause = 0.05
    llm.answer = steps([("list_ideas", {})], reply("Copper is short, and prices are likely to rise."))
    run_agent()
    messages = [message for status, message in seen if status == "PENDING"]
    assert {message["question_id"] for message in messages} == {asked["question_id"]}
    assert (messages[0]["steps"], messages[0]["seconds"]) == (["Looking at your watchlist"], None)
    assert all(message["seconds"] is not None for message in messages if message["answer"])
    answers = [message["answer"] for message in messages if message["answer"]]
    assert len(set(answers)) > 3 and all(
        "Copper is short, and prices are likely to rise.".startswith(a) for a in answers
    )
    [question] = client.get(f"/chats/{asked['chat_id']}").json()["questions"]
    assert question["steps"] == ["Looking at your watchlist", "Weighing it up"] and question["seconds"] is not None
    assert question["answer"] == "Copper is short, and prices are likely to rise."


def test_steps_say_what_a_search_covers(ask, llm):
    searches = [None, ["NOTE"], ["NOTE", "CHAT"], ["NOTE", "CHAT", "WATCHLIST"]]
    calls = [("search", {"question": "Copper", "types": types}) for types in searches]
    llm.answer = steps([*calls, ("open_item", {"type": "NOTE", "id": "x"}), ("made_up", {})], reply())
    assert ask()["questions"][0]["steps"] == [
        "Searching everything you've saved",
        "Searching your notes",
        "Searching your notes and chats",
        "Searching your notes, chats, and watchlist ideas",
        "Reading a note",
        "Weighing it up",
    ]


def test_an_answer_does_not_need_open_pages_to_work(ask, llm, monkeypatch):
    def fail(user_id):
        raise RuntimeError

    monkeypatch.setattr(sockets, "find_open", fail)
    monkeypatch.setattr(live, "SEND_SECONDS", 0.01)
    llm.pause, llm.answer = 0.02, reply()
    [question] = ask()["questions"]
    assert question["answer"] == "It's short."


@pytest.mark.parametrize("plugin", ["anthropic", "openai"])
def test_answers_when_the_provider_refuses_to_say_what_it_thinks_about(client, provider, run_agent, llm, plugin):
    client.put(f"/plugins/{plugin}/key", json={"api_key": "sk-made-up-test-key-0000a1b2"})
    refused = {"message": "Not for this organization", "type": "invalid_request_error"}
    llm.refuse = lambda body: refused if "reasoning" in body or "titles" in str(body.get("thinking")) else None
    llm.answer = lambda body: reply()
    chat = client.post("/chats", json={"question": "Hi"}).json()["chat_id"]
    run_agent()
    assert client.get(f"/chats/{chat}").json()["questions"][0]["answer"] == "It's short."


def test_questions_in_a_chat_are_answered_in_order(ana, llm, run_agent):
    llm.answer = reply()
    chat = ana.post("/chats", json={"question": "One"}).json()["chat_id"]
    ana.post(f"/chats/{chat}/questions", json={"question": "Two"})
    assert run_agent() == 2
    assert [json.loads(body["messages"][-1]["content"])["question"] for _, _, body in llm.calls] == ["One", "Two"]


def test_past_chats_can_be_searched_and_opened(ask, llm, run_queue):
    llm.answer = reply("Rates will fall.")
    chat = ask("Where are rates going?")["id"]
    run_queue(search_worker.handler, "SEARCH_ITEMS")
    [found] = search("ana", "rates")
    assert (found.type, str(found.source_id), found.written_by) == ("CHAT", chat, "JIMMY")
    assert found.text == "The user asked: Where are rates going?\n\nJimmy answered: Rates will fall."
    [opened] = Toolbox("ana").run([Call("open_item", {"type": "CHAT", "id": chat})])
    assert "Rates will fall." in opened


def test_can_search_different_types_at_once(ask, llm, add_idea, run_queue):
    add_idea()
    llm.answer = reply()
    ask()
    run_queue(search_worker.handler, "SEARCH_ITEMS")
    found = Toolbox("ana").run(
        [Call("search", {"question": "copper", "types": types}) for types in (["CHAT"], ["WATCHLIST"], None, ["EMAIL"])]
    )
    assert [{piece["type"] for piece in json.loads(result)} for result in found[:3]] == [
        {"CHAT"},
        {"WATCHLIST"},
        {"CHAT", "WATCHLIST"},
    ]
    assert found[3] == "That didn't work: There's no such type"


def test_a_deleted_chat_is_hidden_but_kept(ana, ask, llm, run_queue, exchanges):
    llm.answer = reply()
    chat = ask()["id"]
    run_queue(search_worker.handler, "SEARCH_ITEMS")
    assert ana.delete(f"/chats/{chat}").status_code == 204
    assert ana.get(f"/chats/{chat}").status_code == 404
    assert ana.delete(f"/chats/{chat}").status_code == 404
    assert ana.get("/chats").json() == []
    assert search("ana", "copper") == []
    asked, opened = Toolbox("ana").run(
        [Call("list_chats", {"start": None, "end": None}), Call("open_item", {"type": "CHAT", "id": chat})]
    )
    assert (asked, opened) == ("Nothing was found.", "Nothing was found.")
    [exchange] = exchanges()
    assert (exchange["answer"], exchange["feature"]) == ("It's short.", "JIMMY")


def test_a_question_in_a_deleted_chat_is_not_answered(ana, llm, run_agent, told):
    chat = ana.post("/chats", json={"question": "Hi"}).json()["chat_id"]
    ana.delete(f"/chats/{chat}")
    assert run_agent() == 1
    assert (llm.calls, told) == ([], [])


def test_everything_the_model_got_is_saved_without_the_key(ask, llm, exchanges):
    llm.answer = steps([("list_ideas", {})], reply())
    ask()
    [exchange] = exchanges()
    assert exchange["prompt_versions"]["introduce_jimmy"] == 1 and "about_notes" in exchange["prompt_versions"]
    file = boto3.client("s3").get_object(Bucket="exchanges", Key=exchange["steps_key"])["Body"].read().decode()
    assert "sk-ant" not in file
    saved = json.loads(file)
    assert saved["calls"] == [{"name": "list_ideas", "arguments": {}, "result": "Nothing was found."}]
    assert saved["instructions"].startswith("You are Jimmy")


def test_other_users_cannot_see_a_chat(ana, ask, llm, add_paper, portfolio):
    llm.answer = reply()
    chat = ask()["id"]
    paper = add_paper().json()["id"]
    ben = {"x-user-id": "ben"}
    assert ana.get("/chats", headers=ben).json() == []
    assert ana.get(f"/chats/{chat}", headers=ben).status_code == 404
    assert ana.post(f"/chats/{chat}/questions", json={"question": "Hi"}, headers=ben).status_code == 404
    assert ana.delete(f"/chats/{chat}", headers=ben).status_code == 404
    items = {"CHAT": chat, "RESEARCH_PAPER": paper, "PORTFOLIO": portfolio}
    items |= {"NOTE": ana.post("/notes", json={"name": "Mine"}).json()["id"]}
    calls = [Call("open_item", {"type": type, "id": id}) for type, id in items.items()]
    calls += [Call(name, {}) for name in ("list_papers", "list_matches", "list_notes", "list_ideas", "list_chats")]
    calls += [Call("list_portfolios", {})]
    assert set(Toolbox("ben").run(calls)) == {"Nothing was found."}
    [month] = Toolbox("ben").run([Call("get_portfolio_month", {"portfolio_id": portfolio, "month": None})])
    assert month.startswith("That didn't work")


def test_looks_up_holdings(portfolio):
    toolbox = Toolbox("ana")
    listed, latest, earlier, missing = toolbox.run(
        [
            Call("list_portfolios", {}),
            Call("get_portfolio_month", {"portfolio_id": portfolio, "month": None}),
            Call("get_portfolio_month", {"portfolio_id": portfolio, "month": "2026-01"}),
            Call("get_portfolio_month", {"portfolio_id": portfolio, "month": "2025-01"}),
        ]
    )
    assert json.loads(listed)[0]["result"][0]["months"] == ["2026-01", "2026-02"]
    result = json.loads(latest)[0]["result"]
    assert result["holdings"] == [{"symbol": "GLD", "name": "Gold fund", "weight_pct": 12.5}]
    assert json.loads(earlier)[0]["result"]["numbers"] == {"cash": "10%"}
    assert json.loads(missing)[0]["result"]["holdings"] is None


def test_lists_and_opens_items(ana, add_paper, add_idea):
    paper, idea = add_paper().json()["id"], add_idea()["id"]
    with psycopg.connect() as conn:
        conn.execute("UPDATE watchlist_check SET status = 'DONE', match_pct = 80, explanation = 'Fits.'")
    note = ana.post("/notes", json={"name": "Rates"}).json()["id"]
    toolbox = Toolbox("ana")
    papers, none, notes, matches, idea_matches, opened, opened_idea, opened_note = toolbox.run(
        [
            Call("list_papers", {"name_contains": "COPPER", "start": "2026-01-01", "end": None}),
            Call("list_papers", {"name_contains": None, "start": None, "end": "2020-01-01"}),
            Call("list_notes", {"name_contains": "rate"}),
            Call("list_matches", {"item_id": None}),
            Call("list_matches", {"item_id": idea}),
            Call("open_item", {"type": "RESEARCH_PAPER", "id": paper}),
            Call("open_item", {"type": "WATCHLIST", "id": idea}),
            Call("open_item", {"type": "NOTE", "id": note}),
        ]
    )
    assert json.loads(papers)[0]["result"][0]["id"] == paper
    assert none == "Nothing was found."
    assert json.loads(notes)[0]["result"][0]["name"] == "Rates"
    [match] = json.loads(matches)[0]["result"]
    assert (match["score"], match["compared_with"], match["compared_with_type"]) == (80, "Copper shortage", "WATCHLIST")
    assert json.loads(idea_matches)[0]["result"] == [match]
    assert "Page 2\nThe refined market" in json.loads(opened)[0]["text"]
    assert json.loads(opened_idea)[0]["name"] == "Copper shortage"
    assert json.loads(opened_note)[0]["text"] == ""


def test_uses_the_plug_ins_the_user_connected(ana, monkeypatch):
    assert "get_filings" not in {tool.name for tool in Toolbox("ana").tools}
    for plugin in ("finnhub", "bigdata"):
        assert ana.put(f"/plugins/{plugin}/key", json={"api_key": f"{plugin}-made-up-key-0000"}).status_code < 300
    news = bigdata.Article("Copper jumps", "Prices rose 3%.", "Wire", "2026-12-01", "https://news.test/1")
    monkeypatch.setattr(bigdata, "search", lambda key, text, start, end: [news] if key.startswith("bigdata") else [])

    def not_in_plan(*_):
        raise plugins.NotInPlan

    monkeypatch.setattr(finnhub, "_get", not_in_plan)
    toolbox = Toolbox("ana")
    found, refused = toolbox.run(
        [
            Call("search_news", {"text": "copper", "start": "2026-11-01", "end": "2026-12-01"}),
            Call("get_earnings", {"symbol": "FCX"}),
        ]
    )
    assert json.loads(found)[0]["headline"] == "Copper jumps"
    assert refused == tools.ERRORS[plugins.NotInPlan]
    source = toolbox.cite(1, "Prices rose 3%.")
    assert (source.name, source.url, source.type) == ("Copper jumps", "https://news.test/1", None)


def test_a_tool_used_wrongly_does_not_stop_the_answer(ask, llm):
    llm.answer = steps(
        [
            ("nothing", {}),
            ("search", {"words": "x"}),
            ("open_item", {"type": "NOTE", "id": "x"}),
            ("list_chats", {"start": "soon"}),
        ],
        reply(),
    )
    [question] = ask()["questions"]
    assert question["status"] == "DONE"
    told = results(llm.calls[-1][2])
    assert told[0] == "There's no such tool."
    assert told[1].startswith("That didn't work") and told[2].startswith("That didn't work")
    assert told[3] == "Something went wrong with this tool."


def test_says_why_there_is_no_answer(ask, llm, told):
    llm.status, llm.error = 401, {"type": "authentication_error", "message": ""}
    [question] = ask()["questions"]
    assert (question["status"], question["problem"]) == ("FAILED", "The provider rejected your saved key.")
    assert question["question"] == "What about copper?"
    assert len(told) == 1
    llm.status, llm.answer = 200, "not JSON"
    [question] = ask()["questions"]
    assert question["problem"] == "The provider didn't give an answer."


def test_needs_a_key(client, ana, run_agent):
    assert client.post("/chats", json={"question": "Hi"}, headers={"x-user-id": "ben"}).status_code == 409
    chat = ana.post("/chats", json={"question": "Hi"}).json()["chat_id"]
    ana.delete("/plugins/anthropic/key")
    run_agent()
    [question] = ana.get(f"/chats/{chat}").json()["questions"]
    assert question["problem"] == "You don't have an Anthropic or OpenAI key saved."


def test_gives_up_when_it_is_cut_off_each_time(ana, llm):
    asked = ana.post("/chats", json={"question": "Hi"}).json()
    worker.handle(asked["question_id"], tries=4)
    [question] = ana.get(f"/chats/{asked['chat_id']}").json()["questions"]
    assert (question["status"], question["problem"], llm.calls) == ("FAILED", "Something went wrong.", [])


def test_a_question_that_did_not_reach_the_queue_is_sent_later(ana, llm, run_agent, monkeypatch):
    llm.answer = reply()
    with monkeypatch.context() as patch:
        patch.setenv("JIMMY_REQUESTS_QUEUE_URL", "https://sqs.us-east-1.amazonaws.com/123456789012/missing")
        chat = ana.post("/chats", json={"question": "Hi"}).json()["chat_id"]
    assert run_agent() == 0
    assert ana.get(f"/chats/{chat}").json()["questions"][0]["status"] == "PENDING"
    assert run_agent() == 1


def test_starts_the_agent_only_when_it_is_stopped(ana, monkeypatch):
    class Ecs:
        count, started = 0, []

        def describe_services(self, cluster, services):
            return {"services": [{"desiredCount": self.count}]}

        def update_service(self, cluster, service, desiredCount):
            self.count = desiredCount
            self.started.append(service)

    ecs, real = Ecs(), boto3.client
    monkeypatch.setattr(requests.boto3, "client", lambda name, **o: ecs if name == "ecs" else real(name, **o))
    monkeypatch.setenv("ECS_CLUSTER", "jimmy")
    monkeypatch.setenv("AGENT_SERVICE", "agent")
    ana.get("/chats")
    ana.get("/chats")
    assert ecs.started == ["agent"]


def test_a_long_question_is_shortened_for_the_name(ana):
    ana.post("/chats", json={"question": "What do my papers say about " + "copper " * 30})
    [chat] = ana.get("/chats").json()
    assert len(chat["name"]) <= 60 and chat["name"].endswith("…")
    assert ana.post("/chats", json={"question": "  "}).status_code == 422
    assert ana.get(f"/chats/{uuid4()}").status_code == 404


def test_the_service_works_on_several_questions_at_once(client, monkeypatch):
    workers = []
    monkeypatch.setattr(worker, "_work", workers.append)
    with TestClient(main.app) as agent:
        assert agent.get("/health").status_code == 200
    assert len(workers) == worker.AT_ONCE

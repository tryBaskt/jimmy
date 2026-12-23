"""The prompts in DynamoDB, and the versions saved with what they lead to."""

import sys

import boto3
import psycopg
import pytest

from api.prompts import publish, store


def versions(table):
    with psycopg.connect() as conn:
        return [saved for (saved,) in conn.execute(f"SELECT prompt_versions FROM {table} ORDER BY created_at")]


@pytest.fixture
def dynamodb_down(client, monkeypatch):
    def stop():
        monkeypatch.setenv("PROMPTS_TABLE", "missing")

    return stop


def test_every_first_version_is_ready_to_use(client):
    assert {file.stem for file in store.FIRST_VERSIONS.iterdir()} == set(store.PLACEHOLDERS)
    for prompt_id in store.PLACEHOLDERS:
        prompt = store.load(prompt_id)
        store._check_placeholders(prompt_id, prompt.text)
        assert prompt.version == 1


def test_a_new_version_is_live_within_a_minute(client, monkeypatch):
    first = store.load("find_research_links_in_email")
    assert store.publish("find_research_links_in_email", "Find them all.\n", "Shorter") == 2
    assert store.load("find_research_links_in_email") == first
    monkeypatch.setattr(store, "CACHE_SECONDS", 0)
    assert store.load("find_research_links_in_email") == store.Prompt(
        "find_research_links_in_email", 2, "Find them all."
    )


def test_the_tenth_version_comes_after_the_ninth(client, monkeypatch):
    monkeypatch.setattr(store, "CACHE_SECONDS", 0)
    for number in range(2, 11):
        store.publish("explain_portfolio_decision", f"Number {number}", "")
    assert store.load("explain_portfolio_decision").text == "Number 10"


def test_deploys_do_not_undo_changes(client):
    store.publish("explain_portfolio_decision", "Better", "")
    store.add_first_versions()
    items = boto3.client("dynamodb").scan(TableName="prompts")["Items"]
    assert sorted(i["version"]["N"] for i in items if i["prompt_id"]["S"] == "explain_portfolio_decision") == ["1", "2"]
    assert store.load("explain_portfolio_decision").text == "Better"


def test_a_version_is_never_replaced(client):
    with pytest.raises(Exception, match="ConditionalCheckFailed"):
        store._add("explain_portfolio_decision", 1, "Other", "")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("No limit", "It needs {searches_left}."),
        (" \n", "The file is empty."),
        ("{searches_left} {month}", "Nothing fills in {month}."),
    ],
)
def test_a_broken_prompt_is_not_published(client, text, message):
    with pytest.raises(store.NotPublished, match=message):
        store.publish("group_changes_into_decisions", text, "")


def test_the_last_one_loaded_is_used_while_dynamodb_is_down(client, dynamodb_down, monkeypatch):
    monkeypatch.setattr(store, "CACHE_SECONDS", 0)
    prompt = store.load("explain_portfolio_decision")
    dynamodb_down()
    assert store.load("explain_portfolio_decision") == prompt
    with pytest.raises(store.PromptUnavailable):
        store.load("group_changes_into_decisions")


def test_nothing_is_added_without_its_prompt(ana, add_paper, dynamodb_down):
    dynamodb_down()
    idea = {"description": "Copper", "llm_model": "claude-sonnet-5-6"}
    assert ana.post("/watchlist", json=idea).status_code == 502
    assert add_paper().status_code == 502
    assert (versions("research_watchlist"), versions("research_papers")) == ([], [])


def test_a_check_waits_for_its_prompt(add_idea, add_paper, run_checks, dynamodb_down, llm):
    add_idea()
    add_paper()
    dynamodb_down()
    assert run_checks(only=1) == 1
    with psycopg.connect() as conn:
        assert conn.execute("SELECT status FROM watchlist_check").fetchone() == ("PENDING",)
    assert llm.calls == []


def test_the_command_shows_and_publishes(client, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(store.os, "environ", store.os.environ)

    def run(*arguments):
        monkeypatch.setattr(sys, "argv", ["publish", "test", *map(str, arguments)])
        publish.main()
        return capsys.readouterr().out

    boto3.client("dynamodb").create_table(
        TableName="jimmy-test-prompts",
        BillingMode="PAY_PER_REQUEST",
        KeySchema=[{"AttributeName": "prompt_id", "KeyType": "HASH"}, {"AttributeName": "version", "KeyType": "RANGE"}],
        AttributeDefinitions=[
            {"AttributeName": "prompt_id", "AttributeType": "S"},
            {"AttributeName": "version", "AttributeType": "N"},
        ],
    )
    file = tmp_path / "explain_portfolio_decision.md"
    file.write_text("Explain it.")
    assert "version 1" in run("explain_portfolio_decision", file, "--note", "First")
    assert run("explain_portfolio_decision") == "Explain it.\n"
    with pytest.raises(SystemExit):
        run("explain_portfolio_decision", file)
    with pytest.raises(SystemExit):
        run("group_changes_into_decisions", file, "--note", "No placeholder")


# --- What is saved with the results ---


def test_ideas_papers_and_checks(add_idea, add_paper, run_checks, llm):
    store.publish("score_paper_to_idea", "Compare. Up to {max_quotes} quotes.", "Shorter")
    add_idea()
    add_paper("One")
    assert versions("watchlist_check") == [None]
    run_checks()
    assert llm.calls[0][2]["system"] == "Compare. Up to 3 quotes."
    llm.answer = {"same_paper": "NO"}
    add_paper("Two")
    assert versions("research_watchlist") == [{"check_and_name_idea": 1}]
    assert versions("research_papers") == [
        {"check_is_research_paper": 1},
        {"check_is_research_paper": 1, "check_possible_duplicate": 1},
    ]
    assert versions("watchlist_check")[0] == {"score_paper_to_idea": 2}


def test_a_comparison_that_fails_is_not_listed(add_paper, llm):
    add_paper("One")
    llm.status = 500
    add_paper("Two")
    assert versions("research_papers")[1] == {"check_is_research_paper": 1}

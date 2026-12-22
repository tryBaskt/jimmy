import json

import psycopg
import pytest
from botocore.exceptions import ClientError, ReadTimeoutError
from psycopg.rows import dict_row

IDEA = {
    "description": "Demand for luxury goods is weakening, even among wealthy shoppers.",
    "counts": "Luxury sales or pricing",
    "does_not_count": "Mass-market retail",
    "llm_model": "claude-sonnet-5-6",
}


@pytest.fixture
def ana(client, provider):
    """A user whose Anthropic key can use one model."""
    client.put("/plugins/anthropic/key", json={"api_key": "sk-ant-made-up-test-key-0000a1b2"})
    provider.models["api.anthropic.com"] = [{"id": "claude-sonnet-5-6", "display_name": "Claude Sonnet 5.6"}]
    return client


def rows():
    with psycopg.connect(row_factory=dict_row) as conn:
        return conn.execute("SELECT * FROM research_watchlist").fetchall()


def test_adds_an_idea_with_the_name_kimi_writes(ana, kimi):
    added = ana.post("/watchlist", json=IDEA)
    assert added.status_code == 201
    assert added.json() == {**IDEA, "id": added.json()["id"], "name": "Luxury slowdown"}
    assert ana.get("/watchlist").json() == [added.json()]
    [request] = kimi.calls
    assert json.loads(request["messages"][0]["content"][0]["text"]) == {
        "idea": IDEA["description"],
        "counts": IDEA["counts"],
        "does_not_count": IDEA["does_not_count"],
    }


def test_only_the_description_and_model_are_required(ana):
    body = {"description": " Copper shortage \n", "counts": "  ", "llm_model": "claude-sonnet-5-6"}
    added = ana.post("/watchlist", json=body).json()
    assert (added["description"], added["counts"], added["does_not_count"]) == ("Copper shortage", None, None)
    for bad in ({**IDEA, "description": "  "}, {**IDEA, "description": "x" * 2001}, {"description": "Copper"}):
        assert ana.post("/watchlist", json=bad).status_code == 422


def test_newest_first(ana, kimi):
    for name in ("First", "Second"):
        kimi.answer = {"valid": True, "reason": "", "name": name}
        ana.post("/watchlist", json=IDEA)
    assert [idea["name"] for idea in ana.get("/watchlist").json()] == ["Second", "First"]


def test_a_refused_idea_is_not_saved_and_says_why(ana, kimi):
    kimi.answer = {"valid": False, "reason": "Name a company, industry, or trend.", "name": ""}
    refused = ana.post("/watchlist", json=IDEA)
    assert (refused.status_code, refused.json()["detail"]) == (400, "Name a company, industry, or trend.")
    assert rows() == []


@pytest.mark.parametrize(
    "answer",
    [
        ClientError({"Error": {"Code": "ThrottlingException"}}, "Converse"),
        ReadTimeoutError(endpoint_url="bedrock"),
        "not json",
        {"valid": True, "reason": "", "name": " "},
    ],
)
def test_nothing_is_saved_when_kimi_cannot_check(ana, kimi, answer):
    kimi.answer = answer
    assert ana.post("/watchlist", json=IDEA).status_code == 502
    assert rows() == []


@pytest.mark.parametrize(
    ("written", "saved"),
    [
        ("Luxury demand slowdown", "Luxury demand"),
        ("Exactly twenty chars", "Exactly twenty chars"),
        ("Electroencephalographically", "Electroencephalograp"),
        ("  Copper   shortage. ", "Copper shortage"),
    ],
)
def test_names_are_never_longer_than_20_characters(ana, kimi, written, saved):
    kimi.answer = {"valid": True, "reason": "", "name": written}
    assert ana.post("/watchlist", json=IDEA).json()["name"] == saved


def test_needs_a_model_the_users_keys_can_use(ana, provider):
    assert ana.post("/watchlist", json={**IDEA, "llm_model": "gpt-6-luna"}).status_code == 409
    assert ana.post("/watchlist", json=IDEA, headers={"x-user-id": "ben"}).status_code == 409
    provider.answer = 401
    assert ana.post("/watchlist", json=IDEA).status_code == 409
    provider.answer = 500
    assert ana.post("/watchlist", json=IDEA).status_code == 502
    assert rows() == []


def test_removing_marks_it_inactive_and_only_its_owner_can(ana):
    idea = ana.post("/watchlist", json=IDEA).json()
    assert ana.get("/watchlist", headers={"x-user-id": "ben"}).json() == []
    ana.delete(f"/watchlist/{idea['id']}", headers={"x-user-id": "ben"})
    assert len(ana.get("/watchlist").json()) == 1
    assert ana.delete(f"/watchlist/{idea['id']}").status_code == 204
    assert ana.get("/watchlist").json() == []
    assert [row["status"] for row in rows()] == ["INACTIVE"]

"""Papers being checked against portfolios, from start to finish. test_profiles.py has the check a new profile starts."""

import json
from uuid import UUID

import psycopg
import pytest

from api.portfolio_checks import checks, interest
from api.portfolios import profiles
from api.portfolios.traits import TRAITS
from api.prompts import store
from api.research_papers.quotes import MAX_QUOTES
from api.watchlist_checks import worker

GOOD = {
    "traits": ["themes", "approach"],
    "explanation": "You look for shortages.",
    "score": 88,
    "evidence": [{"quote": "The refined market moves into a deficit in 2027.", "page": 1}],
}


def make_profile(summary="You look for shortages.") -> profiles.Profile:
    found = {"status": "INFERRED", "finding": "Shortages.", "confidence": "MEDIUM", "evidence": [], "change": None}
    unknown = found | {"status": "NOT_AVAILABLE", "finding": "Hidden"}
    return profiles.Profile(
        summary=summary,
        traits={name: unknown if name == "risk" else found for name in TRAITS},
        holdings=[{"symbol": f"F{n}", "name": f"Fund {n}", "weight_pct": 5, "about": {}} for n in range(20)],
        months=[],
    )


@pytest.fixture
def add_portfolio(ana):
    """A portfolio with a profile."""

    def add(name="Long-term", user="ana"):
        portfolio_id = ana.post("/portfolios", json={"name": name}, headers={"x-user-id": user}).json()["id"]
        with psycopg.connect() as conn:
            [upload_id] = conn.execute(
                "INSERT INTO portfolio_uploads (portfolio_id, status) VALUES (%s, 'DONE') RETURNING id", (portfolio_id,)
            ).fetchone()
        profiles.save(
            portfolio_id=UUID(portfolio_id),
            user_id=user,
            upload_id=upload_id,
            report_month="2026-10",
            months_covered=1,
            llm_model="claude-opus-5-5",
            profile=make_profile(),
        )
        return portfolio_id

    return add


def results(client, paper):
    return client.get(f"/research-papers/{paper['id']}/checks").json()["portfolios"]


def test_a_new_paper_is_checked_against_every_portfolio_with_a_profile(ana, add_portfolio, add_paper, llm, run_checks):
    add_portfolio()
    add_portfolio("Bens", user="ben")
    ana.post("/portfolios", json={"name": "No statements yet"})
    llm.answer = GOOD
    paper = add_paper().json()
    assert (paper["checks"], paper["portfolios"]) == ({"pending": 1, "done": 0, "failed": 0}, [])

    assert run_checks() == 1
    [listed] = ana.get("/research-papers").json()
    assert listed["checks"] == {"pending": 0, "done": 1, "failed": 0}
    assert listed["portfolios"] == [{"portfolio_name": "Long-term", "score": 88}]
    [check] = results(ana, paper)
    assert check | {"id": ""} == {
        "id": "",
        "portfolio_name": "Long-term",
        "status": "DONE",
        "score": 88,
        "traits": ["themes", "approach"],
        "explanation": "You look for shortages.",
        "evidence": [{"quote": "The refined market moves into a deficit in 2027.", "page": 2}],
        "error": None,
    }
    with psycopg.connect() as conn:
        saved = conn.execute(
            "SELECT llm_model, profile_created_at IS NOT NULL, prompt_versions FROM portfolio_checks"
        ).fetchone()
    assert saved == ("claude-opus-5-5", True, {"score_paper_to_portfolio": 1})


def test_what_the_model_gets(ana, add_portfolio, add_paper, llm, run_checks):
    add_portfolio()
    add_paper()
    llm.answer = GOOD
    run_checks()
    [(_, _, body)] = llm.calls
    assert body["system"] == store.load("score_paper_to_portfolio").fill(max_quotes=MAX_QUOTES)
    [file, question] = body["messages"][0]["content"]
    assert file["source"]["media_type"] == "application/pdf"
    profile = json.loads(question["text"].split("\n")[1])
    assert profile["summary"] == "You look for shortages."
    assert profile["findings"]["themes"] == {"finding": "Shortages.", "confidence": "MEDIUM"}
    assert "risk" not in profile["findings"]
    assert len(profile["holdings"]) == interest.MAX_HOLDINGS


def test_only_scores_of_at_least_70_are_highlighted_beside_the_ideas(
    ana, add_portfolio, add_idea, add_paper, llm, run_checks
):
    for name in ("Low", "Seventy", "High"):
        add_portfolio(name)
    add_idea("One")
    add_idea("Two")
    paper = add_paper().json()
    run_checks()
    with psycopg.connect() as conn:
        for name, score in (("Low", 69), ("Seventy", 70), ("High", 95)):
            conn.execute(
                "UPDATE portfolio_checks SET status = 'DONE', error = NULL, score = %s"
                " WHERE portfolio_id = (SELECT id FROM portfolios WHERE name = %s)",
                (score, name),
            )
    [listed] = ana.get("/research-papers").json()
    assert listed["checks"] == {"pending": 0, "done": 5, "failed": 0}
    assert [fit["portfolio_name"] for fit in listed["portfolios"]] == ["High", "Seventy"]
    assert [match["idea_name"] for match in listed["matches"]] == ["One", "Two"]
    assert [check["portfolio_name"] for check in results(ana, paper)] == ["High", "Seventy", "Low"]


@pytest.mark.parametrize(
    ("changes", "score", "traits", "quotes"),
    [
        ({"traits": ["themes", "risk", "themes"]}, 88, ["themes"], 1),  # the profile has nothing on risk
        ({"traits": ["risk"]}, checks.HIGHLIGHT_SCORE - 1, [], 1),
        ({"score": 140}, 100, ["themes", "approach"], 1),
        ({"score": 0}, 0, [], 0),
        ({"evidence": [{"quote": "Made up.", "page": 1}]}, 88, ["themes", "approach"], 0),
    ],
)
def test_the_answer_is_checked(ana, add_portfolio, add_paper, llm, run_checks, changes, score, traits, quotes):
    add_portfolio()
    paper = add_paper().json()
    llm.answer = GOOD | changes
    run_checks()
    [check] = results(ana, paper)
    assert (check["score"], check["traits"], len(check["evidence"])) == (score, traits, quotes)


def test_a_failed_check_says_why(ana, add_portfolio, add_paper, llm, run_checks):
    add_portfolio()
    paper = add_paper().json()
    ana.delete("/plugins/anthropic/key")
    run_checks()
    [check] = results(ana, paper)
    assert (check["status"], check["error"]) == ("FAILED", "You don't have an Anthropic or OpenAI key saved.")


def test_a_check_that_fails_for_now_is_tried_3_times(ana, add_portfolio, add_paper, llm, run_checks):
    add_portfolio()
    paper = add_paper().json()
    llm.status, llm.error = 500, {"type": "x", "message": ""}
    assert run_checks() == 3
    assert results(ana, paper)[0]["error"] == "The provider didn't give an answer."


def test_a_new_profile_replaces_the_checks_of_recent_papers(ana, add_portfolio, add_paper, llm, monkeypatch):
    portfolio_id = add_portfolio()
    recent, old = add_paper("One", name="Recent.pdf").json(), add_paper("Two", name="Old.pdf").json()
    with psycopg.connect() as conn:
        conn.execute("UPDATE research_papers SET created_at = now() - interval '31 days' WHERE id = %s", (old["id"],))
        ids = dict(conn.execute("SELECT research_paper_id::text, id FROM portfolio_checks").fetchall())
    llm.answer = GOOD
    worker.run_portfolio_check(ids[old["id"]])

    # The new profile comes while the recent paper is being checked against the last one
    judge = worker.judge

    def add_profile_first(*args):
        with psycopg.connect() as conn:
            checks.add_for_new_profile(conn, UUID(portfolio_id))
        return judge(*args)

    monkeypatch.setattr(worker, "judge", add_profile_first)
    worker.run_portfolio_check(ids[recent["id"]])
    assert [check["status"] for check in results(ana, recent)] == ["PENDING"]
    assert [check["status"] for check in results(ana, old)] == ["DONE"]

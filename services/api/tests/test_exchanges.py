"""What the AI is asked and answers is saved. The portfolios' and email scans' own tests are in their folders."""

import json


def test_saves_what_kimi_is_asked(add_idea, exchanges):
    add_idea()
    [exchange] = exchanges()
    assert (exchange["feature"], exchange["status"]) == ("WATCHLIST", "DONE")
    assert exchange["prompt_versions"] == {"check_and_name_idea": 1}
    assert json.loads(exchange["question"])["idea"] == "Copper shortage is coming"
    assert json.loads(exchange["answer"])["name"] == "Copper shortage"
    assert exchange["instructions"]


def test_saves_what_the_users_model_is_asked_but_never_the_key(add_idea, add_paper, llm, run_checks, exchanges):
    add_idea()
    add_paper()
    run_checks()
    _, paper_check, check = exchanges()
    assert (paper_check["feature"], paper_check["question"], paper_check["left_out"]) == (
        "RESEARCH_PAPERS",
        None,
        ["question"],
    )
    assert (check["llm_model"], check["prompt_versions"]) == ("claude-sonnet-5-6", {"score_paper_to_idea": 1})
    assert check["pdf_key"].startswith("papers/ana/")
    assert json.loads(check["answer"])["match_pct"] == 92
    assert "sk-ant" not in str(exchanges())


def test_saves_questions_without_an_answer(add_idea, add_paper, llm, run_checks, exchanges):
    llm.status, llm.error = 401, {"type": "authentication_error", "message": "No"}
    add_idea()
    add_paper()
    run_checks()
    failed = exchanges()[-1]
    assert (failed["status"], failed["answer"]) == ("FAILED", None)
    assert "Copper shortage" in failed["question"]


def test_features_work_when_an_exchange_cannot_be_saved(add_idea, exchanges, monkeypatch):
    monkeypatch.setenv("EXCHANGES_BUCKET", "missing")
    assert add_idea()["name"] == "Copper shortage"
    assert exchanges() == []

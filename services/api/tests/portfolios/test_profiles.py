import json
from uuid import UUID

import boto3
import psycopg
from made_up import OCTOBER, account, position, trade

from api import sqs
from api.portfolios import prompts, worker


def test_a_statement_becomes_a_profile(with_news, model, add_report, run_reports, details):
    add_report("2026-10")
    run_reports()
    assert model.steps() == ["read", "describe", "group", "explain", "write"]

    found = details()
    assert found["reports"][0] | {"id": "", "url": ""} == {
        "id": "",
        "url": "",
        "file_name": "2026-10.pdf",
        "report_month": "2026-10",
        "status": "DONE",
        "problem": None,
    }
    assert (found["profile"]["month"], found["profile"]["summary"]) == ("2026-10", "You like oil.")
    assert list(found["profile"]["traits"]) == list(prompts.TRAITS)
    assert found["profile"]["traits"]["style"] == {
        "status": "SHOWN",
        "finding": "Half is in oil.",
        "confidence": "HIGH",
        # The made-up ID is dropped
        "evidence": [{"text": "OIL fund, 50.0% of the portfolio", "month": "2026-10", "page": 2}],
        "change": None,  # there's no last profile to differ from
    }
    [october] = found["decisions"]
    [decision] = october["decisions"]
    assert {(c["symbol"], c["before_pct"], c["after_pct"]) for c in decision["changes"]} == {
        ("AIR", 50, 0),
        ("GOLD", 0, 50),
    }
    # So is the reason that points to news that doesn't exist
    assert [reason["reason"] for reason in decision["reasons"]] == ["Gold rose."]
    assert decision["sources"] == [
        {"headline": "Gold climbs 1", "source": "A newspaper", "date": "2026-10-07", "url": "https://news.test/gold"}
    ]


def test_what_is_saved(with_news, model, portfolio, add_report, run_reports):
    add_report("2026-10")
    run_reports()
    [item] = boto3.client("dynamodb").scan(TableName="profiles")["Items"]
    assert item["portfolio_id"]["S"] == portfolio
    assert item["user_id"]["S"] == "ana"
    assert item["prompt_version"]["N"] == str(prompts.PROMPT_VERSION)
    assert item["llm_model"]["S"] == "claude-opus-5-5"
    assert item["months_covered"]["N"] == "1"
    saved = json.dumps(item)
    assert "5000" not in saved  # no amounts
    assert "5,000" not in saved


def test_searches_are_dated_before_the_trades(with_news, model, add_report, run_reports):
    add_report("2026-10")
    run_reports()
    [search] = with_news.searches
    assert search["query"] == {
        "text": "Why did gold rise?",
        "filters": {"timestamp": {"start": "2026-09-24T00:00:00Z", "end": "2026-10-10T23:59:59Z"}},
    }


def test_one_follow_up_search(with_news, model, add_report, run_reports, details):
    model.another_search = "What did the central bank say?"
    add_report("2026-10")
    run_reports()
    assert [search["query"]["text"] for search in with_news.searches] == ["Why did gold rise?", model.another_search]
    explained = [data for step, data in model.asked if step == "explain"]
    assert [len(data["news"]) for data in explained] == [1, 2]
    assert [data["searches_left"] for data in explained] == [2, 1]


def test_at_most_three_searches(with_news, model, add_report, run_reports):
    new = [position(name, 10, 2_000) for name in "VWXYZ"]
    activity = [trade("SELL", name, 10, 2_000) for name in "ABCDE"] + [
        trade("BUY", name, 10, 2_000) for name in "VWXYZ"
    ]
    model.statements["2026-10"] = [account("2026-10", new, activity)]
    model.group = lambda data, _: {
        "decisions": [
            {"title": c["symbol"], "what_changed": "", "change_ids": [c["id"]], "search": f"About {c['symbol']}"}
            for c in data["changes"]
        ]
    }
    model.another_search = "And then?"
    add_report("2026-10")
    run_reports()
    assert len(with_news.searches) == 3
    assert model.steps().count("explain") == 10


def test_no_searches_without_a_key(bigdata, model, add_report, run_reports, details):
    model.reasons = []
    add_report("2026-10")
    run_reports()
    assert bigdata.searches == []
    assert details()["decisions"][0]["decisions"][0]["reasons"] == []


def test_the_profile_is_written_even_if_searches_fail(with_news, model, add_report, run_reports, details):
    with_news.status, with_news.error = 429, "You've used up your credits."
    add_report("2026-10")
    run_reports()
    assert details()["reports"][0]["status"] == "DONE"
    # Its only reasons pointed to news
    assert details()["decisions"][0]["decisions"][0]["summary"] == "The reason isn't clear."


def test_a_month_without_changes(with_news, model, add_report, run_reports, details):
    add_report("2026-09")
    run_reports()
    assert model.steps() == ["read", "describe", "write"]
    assert with_news.searches == []
    assert details()["decisions"] == [{"month": "2026-09", "decisions": []}]


def test_a_change_the_model_leaves_out_is_still_a_decision(bigdata, model, add_report, run_reports, details):
    model.group = lambda data, _: {
        "decisions": [{"title": "Gold", "what_changed": "", "change_ids": ["C1", "C1", "C9"], "search": ""}]
    }
    add_report("2026-10")
    run_reports()
    [first, second] = details()["decisions"][0]["decisions"]
    assert first["title"] == "Gold"
    assert len(first["changes"]) == len(second["changes"]) == 1
    assert second["title"] in ("Bought GOLD fund", "Sold all of AIR fund")


def test_findings_without_evidence_are_dropped(bigdata, model, add_report, run_reports, details):
    model.traits = {
        "style": {"status": "INFERRED", "evidence_ids": ["P999"]},
        "risk": {"status": "NEEDS_MORE", "evidence_ids": [], "finding": "3 more months"},
    }
    add_report("2026-10")
    run_reports()
    traits = details()["profile"]["traits"]
    assert (traits["style"]["status"], traits["style"]["finding"]) == ("NOT_AVAILABLE", "")
    assert (traits["risk"]["status"], traits["risk"]["finding"]) == ("NEEDS_MORE", "3 more months")


# --- Several months ---


def test_the_oldest_month_is_read_first(bigdata, model, add_report, run_reports, details):
    add_report("2026-10")
    add_report("2026-09")
    run_reports()
    writes = [data for step, data in model.asked if step == "write"]
    assert [data["month"] for data in writes] == ["2026-09", "2026-10"]
    assert writes[0]["last_profile"] is None
    assert writes[1]["last_profile"]["month"] == "2026-09"
    assert [month["month"] for month in writes[1]["history"]] == ["2026-09"]
    # Only what's new is described, because the last profile already says what the rest is
    described = [[s["symbol"] for s in data["securities"]] for step, data in model.asked if step == "describe"]
    assert described == [["OIL", "AIR"], ["GOLD"]]

    found = details()
    assert found["profile"]["month"] == "2026-10"
    assert found["profile"]["traits"]["style"]["change"] == "More gold."
    assert [month["month"] for month in found["decisions"]] == ["2026-10", "2026-09"]


def test_an_older_month_added_later(bigdata, model, add_report, run_reports, details):
    for month in ("2026-10", "2026-09"):
        add_report(month)
        run_reports()
    # It isn't told about October, and October's profile is still the latest
    assert model.asked[-1][1]["history"] == []
    assert details()["profile"]["month"] == "2026-10"


def test_only_one_report_of_a_portfolio_is_read_at_a_time(bigdata, model, add_report, run_reports, details):
    add_report("2026-10")
    add_report("2026-09")
    with psycopg.connect() as conn:
        conn.execute("UPDATE portfolio_reports SET claimed_at = now() WHERE report_month = '2026-09'")
    run_reports()
    assert model.asked == []


# --- Problems ---


def test_a_statement_that_does_not_add_up_is_read_again(bigdata, model, add_report, run_reports, details):
    wrong = [{**OCTOBER[0], "closing_value": "10,120.00"}]
    model.statements["2026-10"], model.second_reading = wrong, OCTOBER
    add_report("2026-10")
    run_reports()
    assert model.steps()[:3] == ["read", "read again", "describe"]
    assert model.asked[1][1]["problems"] == ["the positions are $120 short of the total"]
    assert details()["reports"][0]["problem"] is None


def test_the_user_is_told_if_it_still_does_not_add_up(bigdata, model, add_report, run_reports, details):
    model.statements["2026-10"] = model.second_reading = [{**OCTOBER[0], "closing_value": "10,120.00"}]
    add_report("2026-10")
    run_reports()
    [report] = details()["reports"]
    assert report["status"] == "DONE"
    assert report["problem"] == "Doesn't add up: the positions are $120 short of the total."
    assert model.steps().count("read again") == 1


def test_a_file_that_is_not_a_statement(model, add_report, run_reports, details):
    model.statements["2026-10"] = []
    add_report("2026-10")
    run_reports()
    [report] = details()["reports"]
    assert (report["status"], report["problem"]) == ("FAILED", "This isn't a brokerage statement.")
    assert details()["profile"] is None


def test_a_failed_report_can_be_added_again(bigdata, ana, model, llm, add_report, run_reports, details):
    llm.status, llm.error = 401, {"type": "authentication_error", "message": ""}
    add_report("2026-10")
    run_reports()
    assert details()["reports"][0]["problem"] == "The provider rejected your saved key."
    llm.status = 200
    assert add_report("2026-10").status_code == 204
    run_reports()
    [report] = details()["reports"]
    assert (report["status"], report["problem"]) == ("DONE", None)


def test_a_failure_does_not_stop_the_next_month(bigdata, model, add_report, run_reports, details):
    model.statements["2026-09"] = []
    add_report("2026-09")
    add_report("2026-10")
    run_reports()
    assert [report["status"] for report in details()["reports"]] == ["DONE", "FAILED"]


def test_it_is_tried_again_when_the_provider_is_down(bigdata, model, llm, add_report, run_reports, details):
    llm.status, llm.error = 500, {"type": "api_error", "message": ""}
    add_report("2026-10")
    run_reports(only=1)
    assert details()["reports"][0]["status"] == "PENDING"
    llm.status = 200
    run_reports()
    assert details()["reports"][0]["status"] == "DONE"


def test_it_gives_up_after_three_tries(model, llm, add_report, run_reports, details):
    llm.status, llm.error = 500, {"type": "api_error", "message": ""}
    add_report("2026-10")
    assert run_reports() == sqs.MAX_TRIES
    [report] = details()["reports"]
    assert (report["status"], report["problem"]) == ("FAILED", "The provider didn't give an answer.")


def test_a_report_that_is_always_cut_off_fails(portfolio, add_report, details):
    add_report("2026-10")
    with psycopg.connect() as conn:
        conn.execute("UPDATE portfolio_reports SET claimed_at = now() - interval '16 minutes'")
    worker.run(UUID(portfolio), sqs.MAX_TRIES + 1)
    [report] = details()["reports"]
    assert (report["status"], report["problem"]) == ("FAILED", "Something went wrong.")

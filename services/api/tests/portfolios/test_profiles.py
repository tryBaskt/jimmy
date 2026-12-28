import json
from uuid import UUID

import boto3
import psycopg
import pytest
from made_up import OCTOBER, account, position, trade

from api import sqs
from api.portfolios import reports, worker
from api.portfolios.traits import TRAITS


def test_a_statement_becomes_a_profile(with_news, model, add_upload, run_reports, details):
    add_upload("2026-10")
    run_reports()
    assert model.steps() == ["read", "describe", "group", "explain", "write"]

    found = details()
    assert found["reports"][0] | {"id": "", "url": "", "upload_id": ""} == {
        "id": "",
        "url": "",
        "upload_id": "",
        "upload_status": "DONE",
        "upload_problem": None,
        "file_name": "2026-10.pdf",
        "report_month": "2026-10",
        "status": "DONE",
        "problem": None,
    }
    assert (found["profile"]["month"], found["profile"]["summary"]) == ("2026-10", "You like oil.")
    assert list(found["profile"]["traits"]) == list(TRAITS)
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


def test_what_is_saved(with_news, model, portfolio, add_upload, run_reports):
    add_upload("2026-10")
    run_reports()
    [item] = boto3.client("dynamodb").scan(TableName="profiles")["Items"]
    assert item["portfolio_id"]["S"] == portfolio
    assert item["user_id"]["S"] == "ana"
    versions = {name: value["N"] for name, value in item["prompt_versions"]["M"].items()}
    assert versions == {
        "describe_new_holdings": "1",
        "group_changes_into_decisions": "1",
        "explain_portfolio_decision": "1",
        "write_portfolio_profile": "1",
    }
    assert item["llm_model"]["S"] == "claude-opus-5-5"
    assert item["months_covered"]["N"] == "1"
    saved = json.dumps(item)
    assert "5000" not in saved  # no amounts
    assert "5,000" not in saved


def test_exchanges_are_saved_without_positions_and_trades(with_news, model, add_upload, run_reports, exchanges):
    wrong = [{**OCTOBER[0], "closing_value": "10,120.00"}]
    model.statements["2026-10"], model.second_reading = wrong, OCTOBER
    add_upload("2026-10")
    run_reports()
    saved = {list(exchange["prompt_versions"])[-1]: exchange for exchange in exchanges()}
    assert {id: exchange["left_out"] for id, exchange in saved.items()} == {
        "read_monthly_statement": ["answer"],
        "reread_monthly_statement": ["question", "answer"],
        "describe_new_holdings": [],
        "group_changes_into_decisions": ["question"],
        "explain_portfolio_decision": ["question"],
        "write_portfolio_profile": ["question"],
    }
    assert all(exchange[part] is None for exchange in saved.values() for part in exchange["left_out"])
    assert saved["read_monthly_statement"]["pdf_key"].startswith("reports/")
    assert "You like oil." in saved["write_portfolio_profile"]["answer"]


def test_searches_are_dated_before_the_trades(with_news, model, add_upload, run_reports):
    add_upload("2026-10")
    run_reports()
    [search] = with_news.searches
    assert search["query"] == {
        "text": "Why did gold rise?",
        "filters": {"timestamp": {"start": "2026-09-24T00:00:00Z", "end": "2026-10-10T23:59:59Z"}},
    }


def test_one_follow_up_search(with_news, model, add_upload, run_reports, details):
    model.another_search = "What did the central bank say?"
    add_upload("2026-10")
    run_reports()
    assert [search["query"]["text"] for search in with_news.searches] == ["Why did gold rise?", model.another_search]
    explained = [data for step, data in model.asked if step == "explain"]
    assert [len(data["news"]) for data in explained] == [1, 2]
    assert [data["searches_left"] for data in explained] == [2, 1]


def test_at_most_three_searches(with_news, model, add_upload, run_reports):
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
    add_upload("2026-10")
    run_reports()
    assert len(with_news.searches) == 3
    assert model.steps().count("explain") == 10


def test_no_searches_without_a_key(bigdata, model, add_upload, run_reports, details):
    model.reasons = []
    add_upload("2026-10")
    run_reports()
    assert bigdata.searches == []
    assert details()["decisions"][0]["decisions"][0]["reasons"] == []


def test_the_profile_is_written_even_if_searches_fail(with_news, model, add_upload, run_reports, details):
    with_news.status, with_news.error = 429, "You've used up your credits."
    add_upload("2026-10")
    run_reports()
    assert details()["reports"][0]["status"] == "DONE"
    # Its only reasons pointed to news
    assert details()["decisions"][0]["decisions"][0]["summary"] == "The reason isn't clear."


def test_a_month_without_changes(with_news, model, add_upload, run_reports, details):
    add_upload("2026-09")
    run_reports()
    assert model.steps() == ["read", "describe", "write"]
    [item] = boto3.client("dynamodb").scan(TableName="profiles")["Items"]
    assert set(item["prompt_versions"]["M"]) == {"describe_new_holdings", "write_portfolio_profile"}
    assert with_news.searches == []
    assert details()["decisions"] == [{"month": "2026-09", "decisions": []}]


def test_a_change_the_model_leaves_out_is_still_a_decision(bigdata, model, add_upload, run_reports, details):
    model.group = lambda data, _: {
        "decisions": [{"title": "Gold", "what_changed": "", "change_ids": ["C1", "C1", "C9"], "search": ""}]
    }
    add_upload("2026-10")
    run_reports()
    [first, second] = details()["decisions"][0]["decisions"]
    assert first["title"] == "Gold"
    assert len(first["changes"]) == len(second["changes"]) == 1
    assert second["title"] in ("Bought GOLD fund", "Sold all of AIR fund")


def test_findings_without_evidence_are_dropped(bigdata, model, add_upload, run_reports, details):
    model.traits = {
        "style": {"status": "INFERRED", "evidence_ids": ["P999"]},
        "risk": {"status": "NEEDS_MORE", "evidence_ids": [], "finding": "3 more months"},
    }
    add_upload("2026-10")
    run_reports()
    traits = details()["profile"]["traits"]
    assert (traits["style"]["status"], traits["style"]["finding"]) == ("NOT_AVAILABLE", "")
    assert (traits["risk"]["status"], traits["risk"]["finding"]) == ("NEEDS_MORE", "3 more months")


def read_versions():
    with psycopg.connect() as conn:
        return [versions for (versions,) in conn.execute("SELECT prompt_versions FROM portfolio_reports")]


# --- Several statements ---


def writes(model):
    return [data for step, data in model.asked if step == "write"]


def test_an_upload_leads_to_one_profile(bigdata, model, add_upload, run_reports, details):
    add_upload("2026-10", "2026-09")
    run_reports()
    assert sorted(model.steps()) == sorted(["read", "read", "describe", "group", "explain", "write"])
    [write] = writes(model)
    assert (write["latest_month"], write["last_profile"], write["history"]) == ("2026-10", None, [])
    assert [month["month"] for month in write["new_months"]] == ["2026-09", "2026-10"]
    # September's weights are known, so October's gains can be worked out
    assert any("Return in the month" in number for number in write["new_months"][1]["numbers"])

    found = details()
    assert found["profile"]["month"] == "2026-10"
    assert [(month["month"], len(month["decisions"])) for month in found["decisions"]] == [
        ("2026-10", 1),
        ("2026-09", 0),
    ]
    [item] = boto3.client("dynamodb").scan(TableName="profiles")["Items"]
    assert item["months_covered"]["N"] == "2"
    assert item["upload_id"]["S"] == found["reports"][0]["upload_id"] == found["reports"][1]["upload_id"]


def test_the_profile_waits_for_every_statement(bigdata, model, add_upload, run_reports, details):
    add_upload("2026-10", "2026-09")
    run_reports(only=1)
    assert sorted(report["status"] for report in details()["reports"]) == ["DONE", "PENDING"]
    assert {report["upload_status"] for report in details()["reports"]} == {"PENDING"}
    assert model.steps() == ["read"]
    assert details()["profile"] is None
    run_reports()
    assert len(writes(model)) == 1
    left = [file["Key"] for file in boto3.client("s3").list_objects_v2(Bucket="reports")["Contents"]]
    assert all(key.startswith("reports/") for key in left)  # what was read is deleted


def test_the_next_upload_builds_on_the_last_profile(bigdata, model, add_upload, run_reports, details):
    for month in ("2026-09", "2026-10"):
        add_upload(month)
        run_reports()
    second = writes(model)[1]
    assert second["last_profile"]["month"] == "2026-09"
    assert [month["month"] for month in second["history"]] == ["2026-09"]
    # Only what's new is described, because the last profile already says what the rest is
    described = [[s["symbol"] for s in data["securities"]] for step, data in model.asked if step == "describe"]
    assert described == [["OIL", "AIR"], ["GOLD"]]
    assert details()["profile"]["traits"]["style"]["change"] == "More gold."
    assert [month["month"] for month in details()["decisions"]] == ["2026-10", "2026-09"]


def test_older_months_added_later(bigdata, model, add_upload, run_reports, details):
    for month in ("2026-10", "2026-09"):
        add_upload(month)
        run_reports()
    second = writes(model)[1]
    assert [month["month"] for month in second["history"]] == ["2026-10"]
    # What they own now is still October's
    assert (second["latest_month"], [h["symbol"] for h in second["holdings"]]) == ("2026-10", ["OIL", "GOLD"])
    assert details()["profile"]["month"] == "2026-10"
    assert [month["month"] for month in details()["decisions"]] == ["2026-10", "2026-09"]


def test_earlier_changes_in_the_same_upload(bigdata, model, add_upload, run_reports):
    november = account("2026-11", [position("OIL", 50, 5_000), position("AIR", 50, 5_000)])
    november["activity"] = [
        trade("SELL", "GOLD", 10, 5_000, "2026-11-05"),
        trade("BUY", "AIR", 50, 5_000, "2026-11-05"),
    ]
    model.statements["2026-11"] = [november]
    add_upload("2026-10", "2026-11")
    run_reports()
    explained = [data["earlier_changes"] for step, data in model.asked if step == "explain"]
    assert sorted(len(changes) for changes in explained) == [0, 2]
    [changes] = [changes for changes in explained if changes]
    assert {change["change"] for change in changes} == {"AIR went from 50.0% to 0.0%", "GOLD went from 0.0% to 50.0%"}


def test_two_accounts_for_the_same_month_count_together(bigdata, model, add_upload, run_reports):
    model.statements["2026-10-second"] = [account("2026-10", [position("OIL", 100, 10_000)])]
    add_upload("2026-10", "2026-10-second")
    run_reports()
    [write] = writes(model)
    assert [(h["symbol"], h["weight"]) for h in write["holdings"]] == [("OIL", "75.0%"), ("GOLD", "25.0%")]
    assert len(write["new_months"]) == 1


def test_a_portfolios_profiles_are_written_one_at_a_time(bigdata, model, add_upload, run_reports, details):
    add_upload("2026-09")
    with psycopg.connect() as conn:
        conn.execute("UPDATE portfolio_uploads SET claimed_at = now()")
    add_upload("2026-10")
    run_reports()
    assert model.steps() == ["read", "read"]
    with psycopg.connect() as conn:  # that Lambda was cut off, and the queue sends its message again
        conn.execute("UPDATE portfolio_uploads SET claimed_at = claimed_at - interval '16 minutes', sent_at = NULL")
    worker.send_waiting()
    run_reports()
    assert [write["latest_month"] for write in writes(model)] == ["2026-09", "2026-10"]


def test_profiles_from_before_uploads(bigdata, model, portfolio, add_upload, run_reports, details):
    """Prompt version 1 wrote one for each report."""
    add_upload("2026-09")
    run_reports()
    dynamodb = boto3.client("dynamodb")
    [item] = dynamodb.scan(TableName="profiles")["Items"]
    profile = item["profile"]["M"]
    month = profile.pop("months")["L"][0]["M"]
    profile |= {"numbers": month["numbers"], "decisions": month["decisions"]}
    item["report_id"] = item.pop("upload_id")
    del item["prompt_versions"]
    item["prompt_version"] = {"N": "1"}
    dynamodb.put_item(TableName="profiles", Item=item)

    assert [month["month"] for month in details()["decisions"]] == ["2026-09"]
    add_upload("2026-10")
    run_reports()
    assert [month["month"] for month in writes(model)[1]["history"]] == ["2026-09"]


# --- Problems ---


def test_a_statement_that_does_not_add_up_is_read_again(bigdata, model, add_upload, run_reports, details):
    wrong = [{**OCTOBER[0], "closing_value": "10,120.00"}]
    model.statements["2026-10"], model.second_reading = wrong, OCTOBER
    add_upload("2026-10")
    run_reports()
    assert model.steps()[:3] == ["read", "read again", "describe"]
    assert model.asked[1][1]["problems"] == ["the positions are $120 short of the total"]
    assert details()["reports"][0]["problem"] is None
    assert read_versions() == [{"read_monthly_statement": 1, "reread_monthly_statement": 1}]


def test_the_user_is_told_if_it_still_does_not_add_up(bigdata, model, add_upload, run_reports, details):
    model.statements["2026-10"] = model.second_reading = [{**OCTOBER[0], "closing_value": "10,120.00"}]
    add_upload("2026-10")
    run_reports()
    [report] = details()["reports"]
    assert report["status"] == "DONE"
    assert report["problem"] == "Doesn't add up: the positions are $120 short of the total."
    assert model.steps().count("read again") == 1


def test_a_file_that_is_not_a_monthly_report_is_skipped(model, add_upload, run_reports, details):
    model.is_monthly_report = False  # such as a yearly statement, even if the model copies it out
    add_upload("2026-10")
    run_reports()
    assert model.steps() == ["read"]
    [report] = details()["reports"]
    assert (report["status"], report["problem"]) == ("FAILED", "Skipped, because it isn't a monthly report.")
    assert read_versions() == [{"read_monthly_statement": 1}]
    assert (report["upload_status"], report["upload_problem"]) == ("FAILED", "None of the statements could be read.")
    assert details()["profile"] is None


def test_a_failed_report_can_be_added_again(bigdata, ana, model, llm, add_upload, run_reports, details):
    llm.status, llm.error = 401, {"type": "authentication_error", "message": ""}
    add_upload("2026-10")
    run_reports()
    assert details()["reports"][0]["problem"] == "The provider rejected your saved key."
    llm.status = 200
    assert add_upload("2026-10") == {}
    run_reports()
    [report] = details()["reports"]
    assert (report["status"], report["problem"]) == ("DONE", None)


def test_a_failed_statement_is_left_out_of_the_profile(bigdata, model, add_upload, run_reports, details):
    model.statements["2026-09"] = []
    add_upload("2026-09", "2026-10")
    run_reports()
    assert [month["month"] for month in details()["decisions"]] == ["2026-10"]
    assert [report["status"] for report in details()["reports"]] == ["DONE", "FAILED"]


def test_it_is_tried_again_when_the_provider_is_down(bigdata, model, llm, add_upload, run_reports, details):
    llm.status, llm.error = 500, {"type": "api_error", "message": ""}
    add_upload("2026-10")
    run_reports(only=1)
    assert details()["reports"][0]["status"] == "PENDING"
    llm.status = 200
    run_reports()
    assert details()["reports"][0]["status"] == "DONE"


def test_it_gives_up_after_three_tries(model, llm, add_upload, run_reports, details):
    llm.status, llm.error = 500, {"type": "api_error", "message": ""}
    add_upload("2026-10")
    assert run_reports() == sqs.MAX_TRIES + 1  # the last one is for the upload
    [report] = details()["reports"]
    assert (report["status"], report["problem"]) == ("FAILED", "The provider didn't give an answer.")


def test_an_upload_can_be_added_again_if_its_profile_failed(bigdata, model, add_upload, run_reports, details):
    write, model.write = model.write, lambda *_: {}
    add_upload("2026-10")
    run_reports()
    [report] = details()["reports"]
    assert (report["status"], report["upload_status"]) == ("DONE", "FAILED")
    assert report["upload_problem"] == "The provider didn't give an answer."
    model.write = write
    assert add_upload("2026-10") == {}
    run_reports()
    assert details()["reports"][0]["upload_status"] == "DONE"


CUT_OFF = "UPDATE {} SET claimed_at = now() - interval '16 minutes' RETURNING id"


def test_reading_that_is_always_cut_off_fails(add_upload, details):
    add_upload("2026-10")
    with psycopg.connect() as conn:
        [report_id] = conn.execute(CUT_OFF.format("portfolio_reports")).fetchone()
    worker.read_report(report_id, sqs.MAX_TRIES + 1)
    [report] = details()["reports"]
    assert (report["status"], report["problem"]) == ("FAILED", "Something went wrong.")


def test_writing_that_is_always_cut_off_fails(model, portfolio, add_upload, run_reports, details):
    add_upload("2026-10")
    run_reports(only=1)
    with psycopg.connect() as conn:
        conn.execute(CUT_OFF.format("portfolio_uploads"))
    worker.write_profile(UUID(portfolio), sqs.MAX_TRIES + 1)
    [report] = details()["reports"]
    assert (report["status"], report["upload_problem"]) == ("DONE", "Something went wrong.")


@pytest.mark.parametrize("tries", [2, sqs.MAX_TRIES + 1])
def test_a_saved_profile_is_not_written_again(
    tries, bigdata, model, portfolio, add_upload, run_reports, details, monkeypatch
):
    def database_down(*_):
        raise ConnectionError

    add_upload("2026-10")
    run_reports(only=1)
    with monkeypatch.context() as patch:
        patch.setattr(reports, "finish_upload", database_down)
        with pytest.raises(ConnectionError):
            worker.write_profile(UUID(portfolio))
    assert details()["reports"][0]["upload_status"] == "PENDING"

    with psycopg.connect() as conn:
        conn.execute(CUT_OFF.format("portfolio_uploads"))
    worker.write_profile(UUID(portfolio), tries)
    [report] = details()["reports"]
    assert (report["upload_status"], report["upload_problem"]) == ("DONE", None)
    assert len(writes(model)) == 1
    assert len(boto3.client("dynamodb").scan(TableName="profiles")["Items"]) == 1


def test_a_new_profile_is_checked_against_recent_papers(ana, model, add_paper, add_upload, run_reports, run_checks):
    paper = add_paper().json()
    add_upload("2026-10")
    run_reports()
    model.interest = lambda data, _: {"traits": ["style"], "explanation": "Oil.", "score": 90, "evidence": []}
    assert run_checks() == 1
    assert ana.get("/research-papers").json()[0]["portfolios"] == [{"portfolio_name": "Long-term", "score": 90}]
    [check] = ana.get(f"/research-papers/{paper['id']}/checks").json()["portfolios"]
    assert (check["status"], check["score"]) == ("DONE", 90)


def test_an_upload_that_fails_starts_no_checks(ana, model, add_paper, add_upload, run_reports, run_checks):
    add_paper()
    model.is_monthly_report = False
    add_upload("2026-10")
    run_reports()
    assert run_checks() == 0

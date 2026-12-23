import json

import boto3
import httpx
import psycopg
import pytest

ANTHROPIC = {"api_key": "sk-ant-made-up-test-key-0000a1b2"}
BEN = {"x-user-id": "ben"}


def shown(client, **options):
    return [(a["email"], a["status"], a["scan_frequency"]) for a in client.get("/email-accounts", **options).json()]


def schedules():
    scheduler = boto3.client("scheduler")
    names = [schedule["Name"] for schedule in scheduler.list_schedules(GroupName="scans")["Schedules"]]
    return {name: scheduler.get_schedule(GroupName="scans", Name=name) for name in names}


def rows(sql):
    with psycopg.connect() as conn:
        return conn.execute(sql).fetchall()


def test_the_sign_in_link_only_asks_to_read_email(client, google):
    url = httpx.URL(client.post("/email-accounts/sign-in-link", json={"provider": "GMAIL"}).json()["url"])
    asked = dict(url.params)
    assert asked.pop("state")
    assert (url.host, asked) == (
        "accounts.google.com",
        {
            "client_id": "jimmy",
            "redirect_uri": "https://jimmy.test/plug-ins",
            "response_type": "code",
            "scope": "https://www.googleapis.com/auth/gmail.readonly",
            "access_type": "offline",
            "prompt": "consent select_account",
        },
    )


def test_connects_several_accounts_and_keeps_the_permission_encrypted(client, connect):
    assert connect().status_code == 204
    assert connect("work@example.com").status_code == 204
    assert shown(client) == [("ana@example.com", "ACTIVE", "DAILY"), ("work@example.com", "ACTIVE", "DAILY")]
    assert shown(client, headers=BEN) == []
    assert all(
        b"refresh" not in credentials for (credentials,) in rows("SELECT encrypted_credentials FROM email_accounts")
    )


def test_someone_elses_or_an_old_sign_in_is_refused(client, google, monkeypatch):
    def start(headers=None):
        link = client.post("/email-accounts/sign-in-link", json={"provider": "GMAIL"}, headers=headers).json()["url"]
        return {"code": "good", "state": httpx.URL(link).params["state"]}

    assert client.post("/email-accounts", json=start(BEN)).status_code == 400
    assert client.post("/email-accounts", json={"code": "good", "state": "made up"}).status_code == 400
    monkeypatch.setattr("api.email_accounts.routes.SIGN_IN_SECONDS", -1)
    assert client.post("/email-accounts", json=start()).status_code == 400
    assert shown(client) == []


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ({"scope": "openid"}, 400),
        ({"token_answer": (400, {"error": "invalid_grant"})}, 400),
        ({"token_answer": (500, {})}, 502),
    ],
)
def test_nothing_is_saved_without_permission(client, google, connect, changes, status):
    for name, value in changes.items():
        setattr(google, name, value)
    assert connect().status_code == status
    assert shown(client) == []


def test_schedules_need_both_an_account_and_a_key(client, connect, provider):
    connect()
    assert (schedules(), rows("SELECT scan_since FROM email_accounts")) == ({}, [(None,)])
    client.put("/plugins/bigdata/key", json={"api_key": "made-up-bigdata-key-0000"})
    assert schedules() == {}

    client.put("/plugins/anthropic/key", json=ANTHROPIC)
    [(id, since)] = rows("SELECT id, scan_since FROM email_accounts")
    [schedule] = schedules().values()
    assert (schedule["Name"], schedule["ScheduleExpression"]) == (str(id), "rate(1 day)")
    assert json.loads(schedule["Target"]["Input"]) == {"email_account_id": str(id)}

    # Another key changes nothing, and neither does losing one of two
    client.put("/plugins/openai/key", json={"api_key": "sk-made-up-test-key-0000a1b2"})
    client.delete("/plugins/anthropic/key")
    assert (len(schedules()), rows("SELECT scan_since FROM email_accounts")) == (1, [(since,)])

    client.delete("/plugins/openai/key")
    assert (schedules(), rows("SELECT scan_since FROM email_accounts")) == ({}, [(None,)])
    client.put("/plugins/anthropic/key", json=ANTHROPIC)
    assert rows("SELECT scan_since FROM email_accounts")[0][0] > since


def test_the_frequency_is_for_all_of_the_users_accounts(client, connect):
    client.put("/plugins/anthropic/key", json=ANTHROPIC)
    client.put("/plugins/anthropic/key", json=ANTHROPIC, headers=BEN)
    connect()
    connect("ben@example.com", user="ben")
    body = {"provider": "GMAIL", "scan_frequency": "EVERY_2_WEEKS"}
    assert client.put("/email-accounts/scan-frequency", json=body).status_code == 204
    connect("work@example.com")
    assert [frequency for *_, frequency in shown(client)] == ["EVERY_2_WEEKS"] * 2
    assert sorted(s["ScheduleExpression"] for s in schedules().values()) == ["rate(1 day)"] + ["rate(14 days)"] * 2
    body["scan_frequency"] = "HOURLY"
    assert client.put("/email-accounts/scan-frequency", json=body).status_code == 422


def test_removing_an_account_erases_the_permission_and_its_schedule(client, connect):
    client.put("/plugins/anthropic/key", json=ANTHROPIC)
    connect()
    [account] = client.get("/email-accounts").json()
    client.delete(f"/email-accounts/{account['id']}", headers=BEN)
    assert len(shown(client)) == len(schedules()) == 1

    client.delete(f"/email-accounts/{account['id']}")
    assert (shown(client), schedules()) == ([], {})
    assert rows("SELECT status, encrypted_credentials FROM email_accounts") == [("INACTIVE", None)]

    connect()
    assert [a["id"] for a in client.get("/email-accounts").json()] == [account["id"]]
    assert len(schedules()) == 1


@pytest.mark.parametrize("plugin", ["gmail", "outlook"])
def test_email_plugins_have_no_key(client, plugin):
    assert client.put(f"/plugins/{plugin}/key", json=ANTHROPIC).status_code == 404

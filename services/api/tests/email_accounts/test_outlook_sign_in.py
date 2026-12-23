"""What's different about Outlook. The rest is the same for every provider."""

import httpx
import pytest


def shown(client):
    return [(a["provider"], a["email"], a["scan_frequency"]) for a in client.get("/email-accounts").json()]


def test_the_sign_in_link_only_asks_to_read_email(client, microsoft):
    url = httpx.URL(client.post("/email-accounts/sign-in-link", json={"provider": "OUTLOOK"}).json()["url"])
    asked = dict(url.params)
    assert asked.pop("state")
    assert (url.host, url.path, asked) == (
        "login.microsoftonline.com",
        "/common/oauth2/v2.0/authorize",
        {
            "client_id": "jimmy",
            "redirect_uri": "https://jimmy.test/plug-ins",
            "response_type": "code",
            "scope": "offline_access User.Read Mail.Read",
            "prompt": "select_account",
        },
    )


def test_outlook_accounts_are_separate_from_gmail_ones(client, connect):
    assert connect().status_code == connect(provider="OUTLOOK").status_code == 204
    body = {"provider": "OUTLOOK", "scan_frequency": "WEEKLY"}
    assert client.put("/email-accounts/scan-frequency", json=body).status_code == 204
    assert shown(client) == [("GMAIL", "ana@example.com", "DAILY"), ("OUTLOOK", "ana@example.com", "WEEKLY")]
    client.delete(f"/email-accounts/{client.get('/email-accounts').json()[1]['id']}")
    assert shown(client) == [("GMAIL", "ana@example.com", "DAILY")]


def test_an_account_without_an_email_address_shows_its_sign_in_name(client, connect, microsoft):
    microsoft.profile = {"mail": None, "userPrincipalName": "Ana@Outlook.com"}
    microsoft.scope = "User.Read Mail.Read"
    connect(provider="OUTLOOK")
    assert shown(client) == [("OUTLOOK", "ana@outlook.com", "DAILY")]


@pytest.mark.parametrize(
    ("changes", "status", "reason"),
    [
        ({"scope": "User.Read"}, 400, "Microsoft didn't give permission to read this account's email"),
        ({"token_answer": (400, {"error": "invalid_grant"})}, 400, None),
        ({"token_answer": (400, {"error": "consent_required"})}, 400, None),
        ({"token_answer": (401, {"error": "invalid_client"})}, 502, "Couldn't reach Microsoft"),
        ({"token_answer": (503, {"error": "temporarily_unavailable"})}, 502, None),
    ],
)
def test_nothing_is_saved_without_permission(client, microsoft, connect, changes, status, reason):
    for name, value in changes.items():
        setattr(microsoft, name, value)
    answer = connect(provider="OUTLOOK")
    assert answer.status_code == status
    assert reason in (None, answer.json()["detail"])
    assert shown(client) == []

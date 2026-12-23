import httpx
import psycopg
import pytest
from psycopg.rows import dict_row

from jimmy_common import keys, plugins

KEY = "sk-ant-made-up-test-key-0000a1b2"
OTHER_KEY = "sk-ant-made-up-test-key-0000e5f6"


def row(user_id="ana", plugin_id="anthropic"):
    with psycopg.connect(row_factory=dict_row) as conn:
        return conn.execute(
            "SELECT * FROM user_plugins WHERE user_id = %s AND plugin_id = %s", (user_id, plugin_id)
        ).fetchone()


def shown(client, user_id="ana"):
    listed = client.get("/plugins", headers={"x-user-id": user_id}).json()
    return {plugin["id"]: plugin["key_last4"] for plugin in listed}


def test_lists_the_plugins(client):
    assert shown(client) == {"anthropic": None, "openai": None, "bigdata": None, "gmail": None, "outlook": None}


def test_saved_key_is_encrypted_and_only_its_ending_comes_back(client):
    assert client.put("/plugins/anthropic/key", json={"api_key": f"  {KEY}\n"}).status_code == 204
    assert KEY not in client.get("/plugins").text
    assert shown(client)["anthropic"] == "a1b2"
    saved = row()
    assert KEY.encode() not in saved["encrypted_key"]
    assert keys.decrypt(saved["encrypted_key"], "ana", "anthropic") == KEY


def test_a_key_cannot_be_decrypted_as_another_user(client):
    client.put("/plugins/anthropic/key", json={"api_key": KEY})
    with pytest.raises(Exception, match="InvalidCiphertext"):
        keys.decrypt(row()["encrypted_key"], "ben", "anthropic")


def test_replace_remove_and_connect_again(client):
    client.put("/plugins/anthropic/key", json={"api_key": KEY})
    first = row()
    client.put("/plugins/anthropic/key", json={"api_key": OTHER_KEY})
    assert shown(client)["anthropic"] == "e5f6"

    assert client.delete("/plugins/anthropic/key").status_code == 204
    removed = row()
    assert (removed["status"], removed["encrypted_key"], removed["key_last4"]) == ("INACTIVE", None, None)
    assert shown(client)["anthropic"] is None

    client.put("/plugins/anthropic/key", json={"api_key": KEY})
    again = row()
    assert (again["status"], again["key_last4"]) == ("ACTIVE", "a1b2")
    assert again["created_at"] == first["created_at"]


def test_users_only_see_and_change_their_own_keys(client):
    client.put("/plugins/anthropic/key", json={"api_key": KEY})
    assert shown(client, "ben")["anthropic"] is None
    client.delete("/plugins/anthropic/key", headers={"x-user-id": "ben"})
    assert shown(client)["anthropic"] == "a1b2"


def test_rejects_bad_keys_and_unknown_or_disabled_plugins(client):
    for bad in ("", "short", "has spaces in the middle of it"):
        assert client.put("/plugins/anthropic/key", json={"api_key": bad}).status_code == 422
    assert client.put("/plugins/nope/key", json={"api_key": KEY}).status_code == 404
    with psycopg.connect() as conn:
        conn.execute("UPDATE plugins SET enabled = false WHERE id = 'openai'")
    assert "openai" not in shown(client)
    assert client.put("/plugins/openai/key", json={"api_key": KEY}).status_code == 404


def test_needs_a_user(client):
    client.headers.pop("x-user-id")
    assert client.get("/plugins").status_code == 422


def test_the_key_is_tested_with_its_provider_before_saving(client, provider):
    client.put("/plugins/anthropic/key", json={"api_key": KEY})
    [(url, headers)] = provider.calls
    assert url.startswith("https://api.anthropic.com/")
    assert headers["x-api-key"] == KEY


@pytest.mark.parametrize(
    ("answer", "status"),
    [(401, 400), (403, 400), (500, 502), (429, 502), (httpx.ConnectTimeout("slow"), 502)],
)
def test_a_key_that_does_not_pass_is_never_saved(client, provider, answer, status):
    provider.answer = answer
    assert client.put("/plugins/anthropic/key", json={"api_key": KEY}).status_code == status
    assert row() is None


def test_a_failed_replacement_keeps_the_old_key(client, provider):
    client.put("/plugins/anthropic/key", json={"api_key": KEY})
    provider.answer = 401
    client.put("/plugins/anthropic/key", json={"api_key": OTHER_KEY})
    assert keys.decrypt(row()["encrypted_key"], "ana", "anthropic") == KEY


def test_every_plugin_with_a_key_has_its_file(client):
    assert set(shown(client)) - {"gmail", "outlook"} == set(plugins.PLUGINS)

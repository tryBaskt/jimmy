import httpx
import psycopg
import pytest

ANTHROPIC, OPENAI = "api.anthropic.com", "api.openai.com"
KEYS = {"anthropic": "sk-ant-made-up-test-key-0000a1b2", "openai": "sk-made-up-test-key-00000000c3d4"}


@pytest.fixture
def connected(client, provider):
    for plugin_id, key in KEYS.items():
        assert client.put(f"/plugins/{plugin_id}/key", json={"api_key": key}).status_code == 204
    provider.models = {
        ANTHROPIC: [
            {"id": "claude-sonnet-5-6", "display_name": "Claude Sonnet 5.6"},
            {"id": "claude-haiku-5-5", "display_name": "Claude Haiku 5.5"},
        ],
        OPENAI: [{"id": "gpt-5.5", "created": 1}, {"id": "gpt-6.2-astra", "created": 2}],
    }
    provider.calls.clear()
    return client


def names(access):
    return [(model["provider"], model["name"]) for model in access["models"]]


def test_lists_the_models_of_every_connected_llm(connected, provider):
    access = connected.get("/plugins/models").json()
    assert access["models"][0] == {"id": "claude-sonnet-5-6", "name": "Claude Sonnet 5.6", "provider": "Anthropic"}
    assert names(access) == [
        ("Anthropic", "Claude Sonnet 5.6"),
        ("Anthropic", "Claude Haiku 5.5"),
        ("OpenAI", "GPT-6.2 Astra"),
        ("OpenAI", "GPT-5.5"),
    ]
    sent = {httpx.URL(url).host: headers for url, headers in provider.calls}
    assert sent[ANTHROPIC]["x-api-key"] == KEYS["anthropic"]
    assert sent[OPENAI]["authorization"] == f"Bearer {KEYS['openai']}"


def test_no_llm_connected(client, provider):
    client.put("/plugins/bigdata/key", json={"api_key": "made-up-bigdata-key-0000"})
    provider.calls.clear()
    assert client.get("/plugins/models").json() == {"models": [], "rejected": [], "unavailable": []}
    assert provider.calls == []


def test_removed_keys_and_other_users_keys_are_not_used(connected, provider):
    connected.delete("/plugins/openai/key")
    assert {provider for provider, _ in names(connected.get("/plugins/models").json())} == {"Anthropic"}
    assert connected.get("/plugins/models", headers={"x-user-id": "ben"}).json()["models"] == []


@pytest.mark.parametrize(
    ("answer", "list_name"),
    [(401, "rejected"), (403, "rejected"), (500, "unavailable"), (httpx.ConnectTimeout("slow"), "unavailable")],
)
def test_one_provider_failing_does_not_hide_the_other(connected, provider, answer, list_name):
    provider.answers[ANTHROPIC] = answer
    access = connected.get("/plugins/models").json()
    assert access[list_name] == ["Anthropic"]
    assert names(access) == [("OpenAI", "GPT-6.2 Astra"), ("OpenAI", "GPT-5.5")]


def test_an_answer_that_makes_no_sense_counts_as_unavailable(connected, provider):
    provider.models[OPENAI] = [{"unexpected": True}]
    assert connected.get("/plugins/models").json()["unavailable"] == ["OpenAI"]


def test_a_key_that_cannot_be_decrypted_has_to_be_replaced(connected):
    with psycopg.connect() as conn:
        # Encrypted for another plug-in, so KMS won't decrypt it as this one
        conn.execute(
            "UPDATE user_plugins SET encrypted_key ="
            " (SELECT encrypted_key FROM user_plugins WHERE plugin_id = 'openai') WHERE plugin_id = 'anthropic'"
        )
    assert connected.get("/plugins/models").json()["rejected"] == ["Anthropic"]


def test_openai_models_that_are_not_llms_are_left_out(connected, provider):
    ids = [
        "gpt-6.3-astra",
        "gpt-6-luna",
        "gpt-5.5-pro",
        "gpt-5.4-mini",
        "gpt-4o",
        "o3",
        "gpt-5.5-2026-04-23",
        "gpt-4",
        "gpt-4-turbo",
        "gpt-4-0613",
        "gpt-4-1106-preview",
        "gpt-6.2-cyber",
        "gpt-5.3-codex",
        "gpt-4o-mini-tts",
        "gpt-4o-transcribe",
        "gpt-4o-search-preview",
        "gpt-3.5-turbo",
        "gpt-3.5-turbo-instruct",
        "o3-deep-research",
        "gpt-image-2.6-flare",
        "gpt-realtime-2.1",
        "gpt-live-1.2",
        "gpt-audio-1.5",
        "gpt-oss-120b",
        "text-embedding-3-large",
        "omni-moderation-latest",
        "whisper-1",
        "tts-1",
        "chat-latest",
    ]
    provider.models = {OPENAI: [{"id": id, "created": 0} for id in ids]}
    assert [name for _, name in names(connected.get("/plugins/models").json())] == [
        "GPT-6.3 Astra",
        "GPT-6 Luna",
        "GPT-5.5 Pro",
        "GPT-5.4 Mini",
        "GPT-4o",
        "o3",
    ]

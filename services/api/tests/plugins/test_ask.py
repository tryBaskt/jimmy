"""Asking a user's own model, through the providers' own libraries."""

import pytest

from jimmy_common import plugins

FORMAT = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
MODELS = {"anthropic": "claude-sonnet-5-6", "openai": "gpt-6-luna"}


def ask(plugin_id):
    return plugins.ask(plugin_id, "made-up-key", MODELS[plugin_id], "Compare.", "The paper", FORMAT)


def test_knows_which_provider_has_a_model():
    assert [plugins.provider_of(m) for m in ("claude-haiku-5-5", "gpt-6.2-astra", "o3", "other")] == [
        "anthropic",
        "openai",
        "openai",
        None,
    ]


def test_anthropic_request(llm):
    llm.answer = '{"ok": 1}'
    assert ask("anthropic") == '{"ok": 1}'
    [(path, headers, body)] = llm.calls
    assert (path, headers["authorization"], body["model"]) == (
        "/v1/messages",
        "Bearer made-up-key",
        "claude-sonnet-5-6",
    )
    assert (body["system"], body["messages"]) == ("Compare.", [{"role": "user", "content": "The paper"}])
    assert body["output_config"] == {"format": {"type": "json_schema", "schema": FORMAT}}


def test_openai_request(llm):
    llm.answer = '{"ok": 1}'
    assert ask("openai") == '{"ok": 1}'
    [(path, headers, body)] = llm.calls
    assert (path, headers["authorization"], body["model"]) == ("/v1/responses", "Bearer made-up-key", "gpt-6-luna")
    assert (body["instructions"], body["input"], body["store"]) == ("Compare.", "The paper", False)
    assert body["text"]["format"] == {"type": "json_schema", "name": "answer", "schema": FORMAT, "strict": True}


@pytest.mark.parametrize(
    ("plugin_id", "status", "error", "expected"),
    [
        ("anthropic", 401, {"type": "authentication_error"}, plugins.KeyRejected),
        ("anthropic", 402, {"type": "billing_error"}, plugins.OutOfCredit),
        ("anthropic", 404, {"type": "not_found_error"}, plugins.ModelUnavailable),
        ("anthropic", 429, {"type": "rate_limit_error"}, plugins.RateLimited),
        (
            "anthropic",
            429,
            {"type": "rate_limit_error", "details": {"error_code": "enforced_spend_limit_reached"}},
            plugins.OutOfCredit,
        ),
        ("anthropic", 529, {"type": "overloaded_error"}, plugins.ProviderUnavailable),
        ("openai", 401, {}, plugins.KeyRejected),
        ("openai", 404, {"code": "model_not_found"}, plugins.ModelUnavailable),
        ("openai", 429, {"code": "rate_limit_exceeded", "type": "tokens"}, plugins.RateLimited),
        ("openai", 429, {"code": "x", "type": "insufficient_quota"}, plugins.OutOfCredit),
        ("openai", 429, {"code": "credit_balance_exhausted"}, plugins.OutOfCredit),
        ("openai", 429, {"code": "project_spend_limit_exceeded"}, plugins.OutOfCredit),
        ("openai", 500, {}, plugins.ProviderUnavailable),
    ],
)
def test_errors(llm, plugin_id, status, error, expected):
    llm.status, llm.error = status, {"message": "No", **error}
    with pytest.raises(expected):
        ask(plugin_id)


@pytest.mark.parametrize(("plugin_id", "stop"), [("anthropic", "max_tokens"), ("openai", "incomplete")])
def test_an_answer_that_was_cut_off_is_not_used(llm, plugin_id, stop):
    llm.stop = stop
    with pytest.raises(plugins.ProviderUnavailable):
        ask(plugin_id)

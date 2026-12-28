"""The plug-ins, one file each. Every file has a `key_check` that says how to test a user's key with the provider:
a free request that only reads, given as its address and the headers that carry the key.

For an LLM provider, that request is its list of models, and the file also has:
- `read_models`, which picks out the LLMs
- `has_model`, which says if a model is this provider's
- `ask`, which sends text, and a PDF if there is one, to a model and returns JSON in the format asked for
- `ask_with_tools`, which also lets the model make lookups before it answers

Bigdata.com's and Finnhub's have `TOOLS`, the lookups a model can choose to make. Bigdata.com's also has `search`, which finds
news.
"""

import logging
from collections.abc import Callable

import httpx

from jimmy_common.plugins import anthropic, bigdata, finnhub, openai
from jimmy_common.plugins.errors import (
    KeyRejected,
    ModelUnavailable,
    NotInPlan,
    OutOfCredit,
    ProviderUnavailable,
    RateLimited,
)
from jimmy_common.plugins.models import Model
from jimmy_common.plugins.tools import Call, Tool

__all__ = [
    "Call",
    "KeyRejected",
    "Model",
    "ModelUnavailable",
    "NotInPlan",
    "OutOfCredit",
    "ProviderUnavailable",
    "RateLimited",
    "Tool",
]

log = logging.getLogger(__name__)

# By plug-in id, the same as in the plugins table
PLUGINS = {"anthropic": anthropic, "bigdata": bigdata, "finnhub": finnhub, "openai": openai}
LLM_PLUGINS = [plugin_id for plugin_id, plugin in PLUGINS.items() if hasattr(plugin, "read_models")]


def check_key(plugin_id: str, api_key: str) -> None:
    """Return if the key works, and raise if it doesn't."""
    _get(plugin_id, api_key)


def list_models(plugin_id: str, api_key: str) -> list[Model]:
    """The LLMs this key can use, newest first. Raises like `check_key` if the key doesn't work."""
    response = _get(plugin_id, api_key)
    try:
        return PLUGINS[plugin_id].read_models(response.json()["data"])
    except (ValueError, KeyError, TypeError) as error:
        log.warning("Could not read the models %s sent: %s", plugin_id, type(error).__name__)
        raise ProviderUnavailable from error


def provider_of(model: str) -> str | None:
    """The plug-in id of the LLM provider that has this model."""
    return next((plugin_id for plugin_id in LLM_PLUGINS if PLUGINS[plugin_id].has_model(model)), None)


def ask(
    plugin_id: str,
    api_key: str,
    model: str,
    instructions: str,
    text: str,
    answer_format: dict,
    timeout: float = 240,
    retries: int | None = None,
    pdf: bytes | None = None,
    max_tokens: int = 16_000,
) -> str:
    """Ask the user's own model, on their key. Returns JSON that fits `answer_format`, a JSON schema.

    Raises any of the errors in errors.py. The provider's library waits and tries again first where that can help.
    `timeout` is in seconds, for each try. The model gets the text of each page of the PDF, and a picture of it.
    `max_tokens` is the longest answer allowed, including the model's thinking.
    """
    return PLUGINS[plugin_id].ask(api_key, model, instructions, text, answer_format, timeout, retries, pdf, max_tokens)


def ask_with_tools(
    plugin_id: str,
    api_key: str,
    model: str,
    instructions: str,
    history: list[tuple[str, str]],
    text: str,
    tools: list[Tool],
    run: Callable[[list[Call]], list[str]],
    on_step: Callable[[str], None],
    on_text: Callable[[str], None],
    rounds: int,
    answer_format: dict,
    timeout: float = 240,
    max_tokens: int = 16_000,
) -> str:
    """Like `ask`, but the model can first use `tools`, several at once, for up to `rounds` rounds.

    `run` makes the lookups, and returns the result of each. `history` has the earlier questions and answers.
    `on_step` gets a short line for each thing the model starts to think about, if the provider gives any. `on_text` gets
    its reply so far, each time there's more of it.
    """
    return PLUGINS[plugin_id].ask_with_tools(
        api_key,
        model,
        instructions,
        history,
        text,
        tools,
        run,
        on_step,
        on_text,
        rounds,
        answer_format,
        timeout,
        max_tokens,
    )


def _get(plugin_id: str, api_key: str) -> httpx.Response:
    url, headers = PLUGINS[plugin_id].key_check(api_key)
    try:
        response = httpx.get(url, headers=headers, timeout=10)
    except httpx.HTTPError as error:
        log.warning("Could not reach %s: %s", plugin_id, type(error).__name__)
        raise ProviderUnavailable from error
    if response.status_code in (401, 403):
        raise KeyRejected
    if response.status_code != 200:
        log.warning("%s answered %s", plugin_id, response.status_code)
        raise ProviderUnavailable
    return response

"""Anthropic: Claude models."""

import base64
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from jimmy_common.plugins.errors import KeyRejected, ModelUnavailable, OutOfCredit, ProviderUnavailable, RateLimited
from jimmy_common.plugins.models import Model
from jimmy_common.plugins.tools import Call, Tool

log = logging.getLogger(__name__)

# With the time limit in plugins.ask, the longest wait still fits in a Lambda's 15 minutes
RETRIES = 2

# Lines that say what it's thinking about, while it thinks
TITLES = "thinking-display-titles-2026-12-01"


def key_check(api_key: str) -> tuple[str, dict[str, str]]:
    # Without a limit, only the first 20 models come back
    return "https://api.anthropic.com/v1/models?limit=1000", {"x-api-key": api_key, "anthropic-version": "2023-06-01"}


def read_models(data: list[dict]) -> list[Model]:
    return [Model(model["id"], model["display_name"]) for model in data]  # already newest first


def has_model(model: str) -> bool:
    return model.startswith("claude-")


def ask(
    api_key: str,
    model: str,
    instructions: str,
    text: str,
    answer_format: dict,
    timeout: float,
    retries: int | None,
    pdf: bytes | None,
    max_tokens: int,
) -> str:
    import anthropic  # slow to load, and most requests to the service don't need it

    content = text
    if pdf:
        source = {"type": "base64", "media_type": "application/pdf", "data": base64.b64encode(pdf).decode()}
        content = [{"type": "document", "source": source}, {"type": "text", "text": text}]
    client = anthropic.Anthropic(api_key=api_key, max_retries=RETRIES if retries is None else retries, timeout=timeout)
    with _errors():
        response = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=instructions,
            messages=[{"role": "user", "content": content}],
            output_config={"format": {"type": "json_schema", "schema": answer_format}},
        )
    if response.stop_reason != "end_turn":
        log.warning("Anthropic stopped early: %s", response.stop_reason)
        raise ProviderUnavailable
    return "".join(block.text for block in response.content if block.type == "text")


def ask_with_tools(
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
    timeout: float,
    max_tokens: int,
) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=api_key, max_retries=RETRIES, timeout=timeout)
    messages = []
    for question, answer in history:
        messages += [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]
    messages.append({"role": "user", "content": text})
    titles = True

    def ask_once(tool_choice: str):
        nonlocal titles
        with _errors():
            try:
                return send(tool_choice)
            except anthropic.BadRequestError:
                if not titles:
                    raise
                titles = False  # organizations set up for HIPAA can't have them
                return send(tool_choice)

    def send(tool_choice: str):
        with client.beta.messages.stream(
            model=model,
            max_tokens=max_tokens,
            # Reading the same start of a request again costs much less: the tools and instructions, which every
            # question has, and everything so far, for the next round
            system=[{"type": "text", "text": instructions, "cache_control": {"type": "ephemeral"}}],
            cache_control={"type": "ephemeral"},
            messages=messages,
            tools=[
                {"name": tool.name, "description": tool.description, "input_schema": tool.parameters} for tool in tools
            ],
            tool_choice={"type": tool_choice},
            thinking={"type": "adaptive", "display": "titles" if titles else "omitted"},
            betas=[TITLES] if titles else [],
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": answer_format}},
        ) as stream:
            for event in stream:
                if event.type == "thinking" and event.thinking.strip():  # each is a whole title
                    on_step(event.thinking)
                elif event.type == "text":
                    on_text(event.snapshot)
            return stream.get_final_message()

    for round in range(rounds + 1):
        tool_choice = "auto" if round < rounds else "none"
        response = ask_once(tool_choice)
        if response.stop_reason == "schema_enforcement_failed":  # it can work the second time
            response = ask_once(tool_choice)
        if response.stop_reason != "tool_use":
            break
        calls = [block for block in response.content if block.type == "tool_use"]
        results = run([Call(call.name, call.input) for call in calls])
        messages += [
            {"role": "assistant", "content": response.content},
            {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": call.id, "content": result}
                    for call, result in zip(calls, results)
                ],
            },
        ]
    texts = [block.text for block in response.content if block.type == "text"]
    if response.stop_reason != "end_turn" or not texts:
        log.warning("Anthropic stopped early: %s", response.stop_reason)
        raise ProviderUnavailable
    return texts[-1]


@contextmanager
def _errors() -> Iterator[None]:
    """Turns the library's errors into the ones in errors.py."""
    import anthropic
    import httpx2

    try:
        yield
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as error:
        raise KeyRejected from error
    except anthropic.NotFoundError as error:
        raise ModelUnavailable from error
    except anthropic.EnforcedSpendLimitReachedError as error:
        raise OutOfCredit from error
    except anthropic.RateLimitError as error:
        raise RateLimited from error
    except anthropic.APIError as error:
        status = getattr(error, "status_code", None)
        if status == 402:
            raise OutOfCredit from error
        log.warning("Anthropic didn't answer: %s %s", type(error).__name__, status)
        raise ProviderUnavailable from error
    except httpx2.HTTPError as error:  # the library doesn't turn these into its own while an answer is coming in
        log.warning("Anthropic was cut off: %s", type(error).__name__)
        raise ProviderUnavailable from error

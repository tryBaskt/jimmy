"""OpenAI: GPT models."""

import base64
import json
import logging
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from jimmy_common.plugins.errors import KeyRejected, ModelUnavailable, OutOfCredit, ProviderUnavailable, RateLimited
from jimmy_common.plugins.models import Model
from jimmy_common.plugins.tools import Call, Tool

log = logging.getLogger(__name__)

# With the time limit in plugins.ask, the longest wait still fits in a Lambda's 15 minutes
RETRIES = 2

# Each part of a summary of its thinking starts with one, such as **Comparing the forecasts**
TITLE = re.compile(r"\s*\*\*(.+?)\*\*")

# OpenAI lists every kind of model together and doesn't say which is which, so this goes by the id.
# LLMs start with gpt- or o and a number: gpt-image, gpt-realtime, and text-embedding don't.
LLM = re.compile(r"(gpt-|o)\d")
# Models that start the same way but do something else
OTHER_USES = re.compile(r"audio|codex|cyber|deep-research|image|instruct|realtime|search|transcribe|tts")
# LLMs from before GPT-4o, which can't answer in the format research checks need
TOO_OLD = re.compile(r"gpt-3|gpt-4($|-)")
# A dated copy of a model that is also listed without the date, such as gpt-5.5-2026-04-23 or gpt-4-0613
DATED = re.compile(r"-(\d{4}-\d{2}-\d{2}|\d{4})(-|$)")


def key_check(api_key: str) -> tuple[str, dict[str, str]]:
    return "https://api.openai.com/v1/models", {"authorization": f"Bearer {api_key}"}


def read_models(data: list[dict]) -> list[Model]:
    newest_first = sorted(data, key=lambda model: model["created"], reverse=True)
    ids = [model["id"] for model in newest_first]
    return [Model(id, _name(id)) for id in ids if _is_usable(id)]


def _is_usable(id: str) -> bool:
    return bool(LLM.match(id)) and not (TOO_OLD.match(id) or OTHER_USES.search(id) or DATED.search(id))


def _name(id: str) -> str:
    """gpt-6.2-astra -> GPT-6.2 Astra. OpenAI doesn't send names."""
    if id.startswith("gpt-"):
        version, *rest = id.removeprefix("gpt-").split("-")
        return " ".join([f"GPT-{version}", *(word.capitalize() for word in rest)])
    return id.replace("-", " ")


def has_model(model: str) -> bool:
    return bool(LLM.match(model))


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
    import openai  # slow to load, and most requests to the service don't need it

    question = text
    if pdf:
        data = f"data:application/pdf;base64,{base64.b64encode(pdf).decode()}"
        # High detail, so that small print in charts can be read
        file = {"type": "input_file", "filename": "file.pdf", "file_data": data, "detail": "high"}
        question = [{"role": "user", "content": [file, {"type": "input_text", "text": text}]}]
    client = openai.OpenAI(api_key=api_key, max_retries=RETRIES if retries is None else retries, timeout=timeout)
    with _errors():
        response = client.responses.create(
            model=model,
            instructions=instructions,
            input=question,
            max_output_tokens=max_tokens,
            text={"format": {"type": "json_schema", "name": "answer", "schema": answer_format, "strict": True}},
            store=False,
        )
    return _text(response)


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
    import openai

    client = openai.OpenAI(api_key=api_key, max_retries=RETRIES, timeout=timeout)
    messages = []
    for question, answer in history:
        messages += [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]
    messages.append({"role": "user", "content": text})
    summary = {"reasoning": {"summary": "auto"}}

    def ask_once(tool_choice: str):
        nonlocal summary
        with _errors():
            try:
                return send(tool_choice)
            except openai.BadRequestError:
                if not summary:
                    raise
                summary = {}  # only organizations that OpenAI has verified can have them
                return send(tool_choice)

    def send(tool_choice: str):
        stream = client.responses.create(
            model=model,
            instructions=instructions,
            input=messages,
            max_output_tokens=max_tokens,
            tools=[
                {
                    "type": "function",
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                    "strict": True,
                }
                for tool in tools
            ],
            tool_choice=tool_choice,
            text={"format": {"type": "json_schema", "name": "answer", "schema": answer_format, "strict": True}},
            store=False,
            include=["reasoning.encrypted_content"],  # so that it can go on with its own thinking in the next round
            stream=True,
            **summary,
        )
        return _read(stream, on_step, on_text)

    for round in range(rounds + 1):
        response = ask_once("auto" if round < rounds else "none")
        calls = [item for item in response.output if item.type == "function_call"]
        if not calls or response.status != "completed":
            break
        results = run([Call(call.name, json.loads(call.arguments)) for call in calls])
        messages += response.output
        messages += [
            {"type": "function_call_output", "call_id": call.call_id, "output": result}
            for call, result in zip(calls, results)
        ]
    return _text(response)


def _read(stream, on_step: Callable[[str], None], on_text: Callable[[str], None]):
    """The whole response, once it's there."""
    text, summary, response = "", "", None
    for event in stream:
        if event.type == "response.output_text.delta":
            text += event.delta
            on_text(text)
        elif event.type == "response.reasoning_summary_part.added":
            summary = ""
        elif event.type == "response.reasoning_summary_text.delta":
            had_title = TITLE.match(summary)
            summary += event.delta
            if not had_title and (title := TITLE.match(summary)):
                on_step(title[1])
        elif event.type in ("response.completed", "response.incomplete", "response.failed"):
            response = event.response
    if not response:
        log.warning("OpenAI stopped before the end")
        raise ProviderUnavailable
    return response


def _text(response) -> str:
    if response.status != "completed" or not response.output_text:
        log.warning("OpenAI stopped early: %s", response.status)
        raise ProviderUnavailable
    return response.output_text


@contextmanager
def _errors() -> Iterator[None]:
    """Turns the library's errors into the ones in errors.py."""
    import openai

    try:
        yield
    except (openai.AuthenticationError, openai.PermissionDeniedError) as error:
        raise KeyRejected from error
    except openai.NotFoundError as error:
        raise ModelUnavailable from error
    except openai.RateLimitError as error:
        # OpenAI answers 429 for both. These don't pass by waiting: they need the user to add credit or raise a limit.
        if error.type == "insufficient_quota" or re.search(r"quota|credit|(spend|usage)_limit", error.code or ""):
            raise OutOfCredit from error
        raise RateLimited from error
    except openai.APIError as error:
        log.warning("OpenAI didn't answer: %s %s", type(error).__name__, getattr(error, "status_code", None))
        raise ProviderUnavailable from error

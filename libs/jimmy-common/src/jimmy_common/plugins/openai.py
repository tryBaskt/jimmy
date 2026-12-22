"""OpenAI: GPT models."""

import base64
import logging
import re

from jimmy_common.plugins.errors import KeyRejected, ModelUnavailable, OutOfCredit, ProviderUnavailable, RateLimited
from jimmy_common.plugins.models import Model

log = logging.getLogger(__name__)

# With the time limit in plugins.ask, the longest wait still fits in a Lambda's 15 minutes
RETRIES = 2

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
) -> str:
    import openai  # slow to load, and most requests to the service don't need it

    question = text
    if pdf:
        data = f"data:application/pdf;base64,{base64.b64encode(pdf).decode()}"
        # High detail, so that small print in charts can be read
        file = {"type": "input_file", "filename": "paper.pdf", "file_data": data, "detail": "high"}
        question = [{"role": "user", "content": [file, {"type": "input_text", "text": text}]}]
    client = openai.OpenAI(api_key=api_key, max_retries=RETRIES if retries is None else retries, timeout=timeout)
    try:
        response = client.responses.create(
            model=model,
            instructions=instructions,
            input=question,
            max_output_tokens=16_000,  # includes the model's thinking
            text={"format": {"type": "json_schema", "name": "answer", "schema": answer_format, "strict": True}},
            store=False,
        )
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
    if response.status != "completed" or not response.output_text:
        log.warning("OpenAI stopped early: %s", response.status)
        raise ProviderUnavailable
    return response.output_text

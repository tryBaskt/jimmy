"""OpenAI: GPT models."""

import re

from jimmy_common.plugins.models import Model

# OpenAI lists every kind of model together and doesn't say which is which, so this goes by the id.
# LLMs start with gpt- or o and a number: gpt-image, gpt-realtime, and text-embedding don't.
LLM = re.compile(r"(gpt-|o)\d")
# Models that start the same way but do something else
OTHER_USES = re.compile(r"audio|codex|cyber|deep-research|image|instruct|realtime|search|transcribe|tts")
# A dated copy of a model that is also listed without the date, such as gpt-5.5-2026-04-23 or gpt-4-0613
DATED = re.compile(r"-(\d{4}-\d{2}-\d{2}|\d{4})(-|$)")


def key_check(api_key: str) -> tuple[str, dict[str, str]]:
    return "https://api.openai.com/v1/models", {"authorization": f"Bearer {api_key}"}


def read_models(data: list[dict]) -> list[Model]:
    newest_first = sorted(data, key=lambda model: model["created"], reverse=True)
    ids = [model["id"] for model in newest_first]
    return [Model(id, _name(id)) for id in ids if LLM.match(id) and not OTHER_USES.search(id) and not DATED.search(id)]


def _name(id: str) -> str:
    """gpt-6.2-astra -> GPT-6.2 Astra. OpenAI doesn't send names."""
    if id.startswith("gpt-"):
        version, *rest = id.removeprefix("gpt-").split("-")
        return " ".join([f"GPT-{version}", *(word.capitalize() for word in rest)])
    return id.replace("-", " ")

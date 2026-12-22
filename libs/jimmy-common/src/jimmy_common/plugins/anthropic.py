"""Anthropic: Claude models."""

from jimmy_common.plugins.models import Model


def key_check(api_key: str) -> tuple[str, dict[str, str]]:
    # Without a limit, only the first 20 models come back
    return "https://api.anthropic.com/v1/models?limit=1000", {"x-api-key": api_key, "anthropic-version": "2023-06-01"}


def read_models(data: list[dict]) -> list[Model]:
    return [Model(model["id"], model["display_name"]) for model in data]  # already newest first

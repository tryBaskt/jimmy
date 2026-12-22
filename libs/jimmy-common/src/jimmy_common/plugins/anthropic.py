"""Anthropic: Claude models."""

import base64
import logging

from jimmy_common.plugins.errors import KeyRejected, ModelUnavailable, OutOfCredit, ProviderUnavailable, RateLimited
from jimmy_common.plugins.models import Model

log = logging.getLogger(__name__)

# With the time limit in plugins.ask, the longest wait still fits in a Lambda's 15 minutes
RETRIES = 2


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
) -> str:
    import anthropic  # slow to load, and most requests to the service don't need it

    content = text
    if pdf:
        source = {"type": "base64", "media_type": "application/pdf", "data": base64.b64encode(pdf).decode()}
        content = [{"type": "document", "source": source}, {"type": "text", "text": text}]
    client = anthropic.Anthropic(api_key=api_key, max_retries=RETRIES if retries is None else retries, timeout=timeout)
    try:
        response = client.messages.create(
            model=model,
            max_tokens=16_000,  # includes the model's thinking
            system=instructions,
            messages=[{"role": "user", "content": content}],
            output_config={"format": {"type": "json_schema", "schema": answer_format}},
        )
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
    if response.stop_reason != "end_turn":
        log.warning("Anthropic stopped early: %s", response.stop_reason)
        raise ProviderUnavailable
    return "".join(block.text for block in response.content if block.type == "text")

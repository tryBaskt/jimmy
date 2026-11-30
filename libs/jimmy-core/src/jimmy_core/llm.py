"""Claude chat models, configured once for every service."""

from typing import Literal

from langchain_anthropic import ChatAnthropic

from .settings import get_secret, get_settings

Role = Literal["extract", "enrich", "classify", "profile"]
Effort = Literal["low", "medium", "high", "xhigh", "max"]

DEFAULT_EFFORT: dict[Role, Effort] = {"extract": "medium", "enrich": "medium", "classify": "low", "profile": "high"}


def chat_model(role: Role, *, effort: Effort | None = None, max_tokens: int = 32_000) -> ChatAnthropic:
    """
    A Claude model for one job. The model ID comes from settings (JIMMY_MODEL_<ROLE>).

    - Thinking adapts to the task; effort is the depth control, so it is always set explicitly.
    - Streaming avoids HTTP timeouts on long outputs.
    - Server-side fallbacks retry a refused request on another model instead of failing the run.
    - No temperature/top_p: current models reject sampling parameters.
    """
    settings = get_settings()
    model = {
        "extract": settings.model_extract,
        "enrich": settings.model_enrich,
        "classify": settings.model_classify,
        "profile": settings.model_profile,
    }[role]
    return ChatAnthropic(
        model=model,
        api_key=get_secret(settings.anthropic_secret_arn),
        max_tokens=max_tokens,
        streaming=True,
        reasoning_effort=effort or DEFAULT_EFFORT[role],
        betas=["server-side-fallback-2026-07-01"],
        model_kwargs={"fallbacks": "default"},
        timeout=15 * 60,
        max_retries=3,
    )

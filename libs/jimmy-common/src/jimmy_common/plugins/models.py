from dataclasses import dataclass


@dataclass(frozen=True)
class Model:
    """An LLM a user's key can use."""

    id: str  # what the provider's API calls it
    name: str  # what users see

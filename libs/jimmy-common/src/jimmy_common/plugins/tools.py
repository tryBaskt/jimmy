from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Tool:
    """A lookup a model can choose to make."""

    name: str
    description: str  # tells the model what it gets back, and when to use it
    parameters: dict  # a JSON schema of what the model fills in
    call: Callable  # takes the user's key, then the parameters by name. Returns what can be sent to the model as JSON.

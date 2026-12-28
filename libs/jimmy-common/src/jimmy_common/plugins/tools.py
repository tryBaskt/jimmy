from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Tool:
    """A lookup a model can choose to make."""

    name: str
    description: str  # tells the model what it gets back, and when to use it
    parameters: dict  # a JSON schema of what the model fills in
    call: Callable  # takes the user's key, then the parameters by name. Returns what can be sent to the model as JSON.
    doing: str  # what the user sees while it runs, such as Looking up earnings


@dataclass(frozen=True)
class Call:
    """A lookup that a model chose to make."""

    name: str
    arguments: dict


def parameters(**properties: dict) -> dict:
    # OpenAI wants every parameter to be required, so the ones that can be left out are null instead
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def date_parameter(meaning: str) -> dict:
    return {"type": ["string", "null"], "description": f"{meaning}, as YYYY-MM-DD. Null for no limit."}

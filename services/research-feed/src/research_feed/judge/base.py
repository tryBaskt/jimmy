"""
Context providers: each turns one source of knowledge about the user into a block of text for the judge.
To give the judge a new input (e.g. the interaction profile), add a module here with a @register class.
"""

import importlib
import pkgutil
from typing import Protocol

from ..models import ContextBlock


class ContextProvider(Protocol):
    name: str
    version: str

    def build(self, user_id: str) -> ContextBlock | None:
        """The block for this user, or None if this source has nothing yet."""
        ...


_PROVIDERS: dict[str, ContextProvider] = {}


def register(cls: type) -> type:
    instance = cls()
    _PROVIDERS[instance.name] = instance
    return cls


def providers() -> list[ContextProvider]:
    package = importlib.import_module(__package__)
    for info in pkgutil.iter_modules(package.__path__):
        if info.name not in ("base", "judge"):
            importlib.import_module(f"{__package__}.{info.name}")
    return list(_PROVIDERS.values())


def context_blocks(user_id: str) -> list[ContextBlock]:
    return [block for p in providers() if (block := p.build(user_id)) is not None]

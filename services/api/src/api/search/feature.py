"""What a feature gives Jimmy: what it is, its items' passages, its items in full, and exact lookups in its records."""

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from api.search.items import Type
from api.search.passages import Content
from jimmy_common.plugins.tools import Tool


@dataclass(frozen=True)
class Opened:
    """One item in full."""

    name: str
    text: str


@dataclass(frozen=True)
class Feature:
    type: Type
    called: str  # what one item is called, such as note
    about: str  # the prompt that tells Jimmy what it holds, what its data means, and what it doesn't have
    count: str  # SQL that counts a user's items, with %s for the user's ID
    read: Callable[[UUID], Content | None]  # an item's passages, by its ID. None if it's gone.
    open: Callable[[str, UUID], Opened | None]  # takes the user's ID too. None if they have no such item.
    lookups: tuple[Tool, ...] = ()  # `call` takes the user's ID, then the parameters by name

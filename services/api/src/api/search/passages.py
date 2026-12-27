"""What a feature hands over so that its items can be searched: their text, split into passages."""

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

# Usually a paragraph or two
MAX_CHARACTERS = 1_200


@dataclass(frozen=True)
class Passage:
    text: str
    place: str  # where in the item, such as page 6
    written_by: Literal["USER", "SOMEONE_ELSE", "JIMMY"]
    about_user: bool  # whether Jimmy can learn about the user from it
    details: dict = field(default_factory=dict)
    item_date: date | None = None  # only if it's not the item's


@dataclass(frozen=True)
class Content:
    name: str
    item_date: date
    passages: list[Passage]


def split(text: str) -> list[str]:
    """Pieces of up to MAX_CHARACTERS that end where a paragraph does if they can, or else a sentence, or a word."""
    pieces = [""]
    for part in _parts(text.strip()):
        if len(pieces[-1]) + len(part.rstrip()) > MAX_CHARACTERS:
            pieces.append("")
        pieces[-1] += part
    return [piece.strip() for piece in pieces if piece.strip()]


def _parts(text: str) -> list[str]:
    """Paragraphs, with the ones that are too long cut up. Together they are the whole text."""
    parts = [text]
    for ending in (r"(?<=\n)(?=\s*\n)|(?<=[.!?:]\n)", r"(?<=[.!?]\s)", r"(?<=\s)"):
        parts = [
            piece for part in parts for piece in (re.split(ending, part) if len(part) > MAX_CHARACTERS else [part])
        ]
    return [part[at : at + MAX_CHARACTERS] for part in parts for at in range(0, len(part), MAX_CHARACTERS)]

"""Parser plug-in interface and registry. To support a new broker, add a module with a @register class."""

import re
from typing import Protocol

from ..models import ParsedDocument


class Parser(Protocol):
    name: str

    def can_parse(self, filename: str, data: bytes) -> bool: ...

    def parse(self, filename: str, data: bytes, document_id: str) -> ParsedDocument: ...


_PARSERS: list[Parser] = []


def register(cls: type) -> type:
    _PARSERS.append(cls())
    return cls


def registered_parsers() -> list[Parser]:
    from . import robinhood_csv, robinhood_pdf  # noqa: F401  (registers on import; specific parsers first)

    return list(_PARSERS)


def parse_document(filename: str, data: bytes, document_id: str) -> ParsedDocument:
    for parser in registered_parsers():
        if parser.can_parse(filename, data):
            parsed = parser.parse(filename, data, document_id)
            # Identical rows in one document (e.g. two equal buys on one day) must keep distinct ids.
            seen: dict[str, int] = {}
            for t in parsed.transactions:
                seen[t.id] = seen.get(t.id, 0) + 1
                if seen[t.id] > 1:
                    t.id = f"{t.id}-{seen[t.id]}"
            days = [t.day for t in parsed.transactions] + [s.day for s in parsed.snapshots]
            if days:
                parsed.period_start = parsed.period_start or min(days)
                parsed.period_end = parsed.period_end or max(days)
            return parsed
    raise ValueError(f"No parser can read {filename}.")


_ACCOUNT_NUMBERS = re.compile(r"(?i)(account(?: ending in| #|:)?\s*\**)(\d{3,})")


def redact(text: str) -> str:
    """Removes account numbers from free text before it is stored or sent to a model."""
    return _ACCOUNT_NUMBERS.sub(lambda m: m.group(1) + "****", text)

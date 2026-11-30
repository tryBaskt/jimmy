"""The enricher template, the registry, and the context every enricher receives."""

import importlib
import pkgutil
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any, ClassVar

from jimmy_core.providers import EventsProvider, NewsProvider, PriceProvider
from pydantic import BaseModel

from ..models import Portfolio, Position, Transaction


class Level(StrEnum):
    TRADE = "trade"
    POSITION = "position"
    PORTFOLIO = "portfolio"


Subject = Transaction | Position | Portfolio


class Results:
    """Enrichment results so far, by enricher name and subject id (as plain dicts)."""

    def __init__(self) -> None:
        self._data: dict[str, dict[str, dict]] = {}

    def put(self, enricher: str, subject_id: str, result: dict) -> None:
        self._data.setdefault(enricher, {})[subject_id] = result

    def get(self, enricher: str, subject_id: str) -> dict | None:
        return self._data.get(enricher, {}).get(subject_id)

    def all(self, enricher: str) -> dict[str, dict]:
        return dict(self._data.get(enricher, {}))


@dataclass
class Context:
    portfolio: Portfolio
    prices: PriceProvider
    news: NewsProvider
    events: EventsProvider
    results: Results = field(default_factory=Results)
    as_of: date = field(default_factory=date.today)
    settings: dict[str, Any] = field(default_factory=dict)  # per-enricher tuning, e.g. {"importance": {...}}
    report: Callable[[str], None] = lambda message: None  # progress messages for the web app

    def __post_init__(self) -> None:
        self._trades = {t.id: t for t in self.portfolio.transactions}
        self._positions = {p.symbol: p for p in self.portfolio.positions}

    def config(self, enricher: str) -> dict[str, Any]:
        return self.settings.get(enricher, {})

    def trade(self, trade_id: str) -> Transaction | None:
        return self._trades.get(trade_id)

    def position(self, symbol: str) -> Position | None:
        return self._positions.get(symbol)


class Enricher(ABC):
    """
    One question about one kind of subject.

    name        unique id, also the key results are stored under
    version     bump when the logic changes; stored results from older versions are recomputed
    level       what it looks at: TRADE, POSITION or PORTFOLIO
    depends_on  enrichers whose results it reads (they always run first)
    """

    name: ClassVar[str]
    version: ClassVar[str] = "1"
    level: ClassVar[Level]
    depends_on: ClassVar[tuple[str, ...]] = ()

    def applies_to(self, subject: Subject, ctx: Context) -> bool:
        """Should this enricher run on this subject? Cheap enrichers say yes to everything."""
        return True

    def select(self, subjects: list[Subject], ctx: Context) -> list[Subject]:
        """Which subjects to run on. Override to rank and cap expensive enrichers."""
        return [s for s in subjects if self.applies_to(s, ctx)]

    def fingerprint_extra(self, subject: Subject, ctx: Context) -> str:
        """Inputs beyond the subject itself that should trigger a recompute when they change."""
        return ""

    @abstractmethod
    def run(self, subject: Subject, ctx: Context) -> BaseModel:
        """Does the work and returns a typed result. Return empty results rather than raising for missing data."""

    def summarize(self, subject: Subject, result: dict, ctx: Context) -> str | None:
        """One line of evidence for the profile writer, or None to leave it out."""
        return None


_REGISTRY: dict[str, type[Enricher]] = {}


def register(cls: type[Enricher]) -> type[Enricher]:
    if cls.name in _REGISTRY and _REGISTRY[cls.name] is not cls:
        raise ValueError(f"Two enrichers are named {cls.name!r}.")
    _REGISTRY[cls.name] = cls
    return cls


def all_enrichers() -> list[Enricher]:
    """Imports every module under trade/, position/ and portfolio/ (registering them) and returns instances."""
    for package in ("trade", "position", "portfolio"):
        module = importlib.import_module(f"{__package__}.{package}")
        for info in pkgutil.iter_modules(module.__path__):
            importlib.import_module(f"{module.__name__}.{info.name}")
    return [cls() for cls in _REGISTRY.values()]

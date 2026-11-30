"""Provider interfaces. Code depends on these, never on a specific vendor."""

from datetime import date, datetime
from typing import Protocol

import pandas as pd
from pydantic import BaseModel


class Instrument(BaseModel):
    symbol: str
    name: str | None = None
    kind: str = "unknown"  # "stock", "etf", "fund", "unknown"
    sector: str | None = None
    industry: str | None = None
    category: str | None = None  # fund category, e.g. "Foreign Large Blend"
    country: str | None = None


class CompanyMatch(BaseModel):
    entity_id: str
    name: str
    ticker: str | None = None
    sector: str | None = None
    industry: str | None = None


class NewsDoc(BaseModel):
    id: str
    headline: str
    timestamp: datetime | None = None
    source: str | None = None
    document_type: str | None = None
    url: str | None = None
    passages: list[str] = []


class PriceProvider(Protocol):
    def daily(self, symbol: str, start: date, end: date) -> pd.DataFrame:
        """Daily adjusted closes and volume, indexed by date (columns: close, volume)."""
        ...

    def instrument(self, symbol: str) -> Instrument: ...


class NewsProvider(Protocol):
    def find_company(self, query: str) -> list[CompanyMatch]: ...

    def search(
        self,
        text: str,
        start: datetime,
        end: datetime,
        entity_ids: list[str] | None = None,
        max_docs: int = 10,
    ) -> list[NewsDoc]:
        """Documents published in [start, end]. `end` must not be after the moment being explained."""
        ...


class EventsProvider(Protocol):
    def earnings_dates(self, entity_id: str, start: date, end: date) -> list[date]: ...

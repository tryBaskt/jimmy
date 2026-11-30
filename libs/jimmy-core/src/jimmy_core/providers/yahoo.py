"""
Yahoo Finance via the unofficial `yfinance` package.
Fine for daily prices and instrument metadata; survivorship-biased (delisted tickers are missing).
"""

from datetime import date, timedelta

import pandas as pd
import yfinance as yf

from ..cache import Cache, default_cache
from .base import Instrument

DAY = 24 * 3600


class YahooProvider:
    def __init__(self, cache: Cache | None = None):
        self.cache = cache or default_cache()

    def daily(self, symbol: str, start: date, end: date) -> pd.DataFrame:
        """Fetches (and caches for a day) the full daily history once per symbol, then slices."""
        key = f"yahoo:daily:{symbol.upper()}"
        cached = self.cache.get(key)
        if cached is None or cached["start"] > start.isoformat():
            fetch_start = min(start, date.today() - timedelta(days=3 * 365))
            frame = yf.Ticker(symbol).history(start=fetch_start.isoformat(), interval="1d", auto_adjust=True)
            rows = []
            if not frame.empty:
                index = pd.DatetimeIndex(frame.index).tz_localize(None).normalize()
                for day, close, volume in zip(index, frame["Close"], frame["Volume"], strict=True):
                    if pd.notna(close) and close > 0:
                        rows.append([day.date().isoformat(), float(close), float(volume or 0)])
            cached = {"start": fetch_start.isoformat(), "rows": rows}
            self.cache.set(key, cached, ttl_seconds=DAY)
        frame = pd.DataFrame(cached["rows"], columns=["day", "close", "volume"])
        if frame.empty:
            return pd.DataFrame(columns=["close", "volume"])
        frame.index = pd.to_datetime(frame.pop("day"))
        return frame.loc[(frame.index >= pd.Timestamp(start)) & (frame.index <= pd.Timestamp(end))]

    def instrument(self, symbol: str) -> Instrument:
        key = f"yahoo:info:{symbol.upper()}"
        cached = self.cache.get(key)
        if cached is not None:
            return Instrument(**cached)
        try:
            info = yf.Ticker(symbol).info or {}
        except Exception:  # noqa: BLE001 - Yahoo fails often; metadata is optional
            info = {}
        quote_type = (info.get("quoteType") or "").upper()
        kind = {"EQUITY": "stock", "ETF": "etf", "MUTUALFUND": "fund"}.get(quote_type, "unknown")
        result = Instrument(
            symbol=symbol.upper(),
            name=info.get("longName") or info.get("shortName"),
            kind=kind,
            sector=info.get("sector"),
            industry=info.get("industry"),
            category=info.get("category"),
            country=info.get("country"),
        )
        self.cache.set(key, result.model_dump(), ttl_seconds=30 * DAY)
        return result

"""Small price helpers shared by enrichers."""

from datetime import date, timedelta

import pandas as pd

from .base import Context


def closes(ctx: Context, symbol: str, start: date, end: date) -> pd.DataFrame:
    frame = ctx.prices.daily(symbol, start, end)
    return frame if frame is not None else pd.DataFrame(columns=["close", "volume"])


def day_index(frame: pd.DataFrame, day: date) -> int | None:
    """Index of the first trading day on or after `day` (the trade's day 0), or None."""
    if frame.empty:
        return None
    i = int(frame.index.searchsorted(pd.Timestamp(day)))
    return i if i < len(frame) else None


def window(frame: pd.DataFrame, start_i: int, end_i: int) -> float | None:
    if start_i < 0 or end_i >= len(frame) or start_i >= end_i:
        return None
    return float(frame["close"].iloc[end_i] / frame["close"].iloc[start_i] - 1)


def around(ctx: Context, symbol: str, day: date, before_days: int, after_days: int) -> pd.DataFrame:
    return closes(ctx, symbol, day - timedelta(days=before_days), min(day + timedelta(days=after_days), ctx.as_of))


def pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:+.1f}%"

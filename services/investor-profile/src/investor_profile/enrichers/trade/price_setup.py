"""What the price was doing before the trade."""

import math

from pydantic import BaseModel

from ...models import Transaction
from ..base import Context, Enricher, Level, register
from ..marketdata import around, day_index, pct, window


class PriceSetup(BaseModel):
    return_5d: float | None = None
    return_20d: float | None = None
    return_60d: float | None = None
    from_52w_high: float | None = None
    from_52w_low: float | None = None
    volume_ratio: float | None = None  # trade-day volume vs the prior 20-day average
    move_z: float | None = None  # prior 5-day move in units of normal 5-day volatility


@register
class PriceSetupEnricher(Enricher):
    name = "price_setup"
    level = Level.TRADE

    def run(self, subject: Transaction, ctx: Context) -> PriceSetup:
        frame = around(ctx, subject.symbol or "", subject.day, before_days=400, after_days=3)
        zero = day_index(frame, subject.day)
        if zero is None or zero < 2:
            return PriceSetup()
        prior = zero - 1  # last close before the trade day
        history = frame.iloc[max(0, prior - 251) : prior + 1]
        daily = frame["close"].iloc[: prior + 1].pct_change().dropna().tail(60)
        vol5 = float(daily.std() * math.sqrt(5)) if len(daily) > 10 else None
        r5 = window(frame, prior - 5, prior)
        volumes = frame["volume"].iloc[max(0, zero - 20) : zero]
        return PriceSetup(
            return_5d=r5,
            return_20d=window(frame, prior - 20, prior),
            return_60d=window(frame, prior - 60, prior),
            from_52w_high=float(history["close"].iloc[-1] / history["close"].max() - 1),
            from_52w_low=float(history["close"].iloc[-1] / history["close"].min() - 1),
            volume_ratio=float(frame["volume"].iloc[zero] / volumes.mean()) if volumes.mean() else None,
            move_z=(r5 / vol5) if (r5 is not None and vol5) else None,
        )

    def summarize(self, subject: Transaction, result: dict, ctx: Context) -> str | None:
        return None  # used by other enrichers; individual trade setups are too granular for the profile

    @staticmethod
    def describe(result: dict) -> str:
        return (
            f"prior 5d {pct(result.get('return_5d'))}, 20d {pct(result.get('return_20d'))}, "
            f"{pct(result.get('from_52w_high'))} from 52-week high"
        )

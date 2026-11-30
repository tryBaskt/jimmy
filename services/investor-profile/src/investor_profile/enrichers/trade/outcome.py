"""How the stock did after the trade, against the market (SPY)."""

from pydantic import BaseModel

from ...models import Transaction
from ..base import Context, Enricher, Level, register
from ..marketdata import around, day_index, window

BENCHMARK = "SPY"
HORIZONS = (5, 20, 60)


class Outcome(BaseModel):
    excess_5d: float | None = None
    excess_20d: float | None = None
    excess_60d: float | None = None
    raw_20d: float | None = None


@register
class OutcomeEnricher(Enricher):
    name = "outcome"
    level = Level.TRADE

    def fingerprint_extra(self, subject: Transaction, ctx: Context) -> str:
        # Recompute until the longest horizon has passed.
        return str(min((ctx.as_of - subject.day).days, 100))

    def run(self, subject: Transaction, ctx: Context) -> Outcome:
        stock = around(ctx, subject.symbol or "", subject.day, before_days=5, after_days=120)
        bench = around(ctx, BENCHMARK, subject.day, before_days=5, after_days=120)
        zs, zb = day_index(stock, subject.day), day_index(bench, subject.day)
        if zs is None or zb is None:
            return Outcome()
        values: dict[str, float | None] = {}
        for h in HORIZONS:
            s, b = window(stock, zs, zs + h), window(bench, zb, zb + h)
            values[f"excess_{h}d"] = (s - b) if (s is not None and b is not None) else None
        return Outcome(**values, raw_20d=window(stock, zs, zs + 20))

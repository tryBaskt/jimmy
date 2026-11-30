"""Whether the trade happened close to the company's earnings (single stocks only)."""

from datetime import timedelta

from pydantic import BaseModel

from ...models import Transaction
from ..base import Context, Enricher, Level, register

WINDOW_DAYS = 10


class EarningsProximity(BaseModel):
    days_since_earnings: int | None = None
    days_to_earnings: int | None = None


@register
class EarningsProximityEnricher(Enricher):
    name = "earnings_proximity"
    level = Level.TRADE

    def applies_to(self, subject: Transaction, ctx: Context) -> bool:
        return bool(subject.symbol) and ctx.prices.instrument(subject.symbol).kind == "stock"

    def run(self, subject: Transaction, ctx: Context) -> EarningsProximity:
        matches = ctx.news.find_company(subject.symbol or "")
        match = next(
            (m for m in matches if (m.ticker or "").upper() == subject.symbol), matches[0] if matches else None
        )
        if not match:
            return EarningsProximity()
        dates = ctx.events.earnings_dates(
            match.entity_id, subject.day - timedelta(days=WINDOW_DAYS), subject.day + timedelta(days=WINDOW_DAYS)
        )
        before = [(subject.day - d).days for d in dates if d <= subject.day]
        after = [(d - subject.day).days for d in dates if d > subject.day]
        return EarningsProximity(
            days_since_earnings=min(before) if before else None, days_to_earnings=min(after) if after else None
        )

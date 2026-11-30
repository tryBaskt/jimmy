"""Concentration, trading frequency, shorting and how much of the activity is recurring."""

from pydantic import BaseModel

from ...models import Portfolio
from ..base import Context, Enricher, Level, register


class RiskStyle(BaseModel):
    months_of_history: float
    trades_per_month: float
    distinct_symbols: int
    top1_weight: float | None
    top5_weight: float | None
    short_trades: int
    recurring_share: float  # share of buys that look like an automatic plan
    sells_to_buys: float


@register
class RiskStyleEnricher(Enricher):
    name = "risk_style"
    level = Level.PORTFOLIO
    depends_on = ("allocation", "importance")

    def run(self, subject: Portfolio, ctx: Context) -> RiskStyle:
        trades = subject.trades
        days = [t.day for t in trades]
        months = max(((max(days) - min(days)).days / 30.4) if days else 0, 1.0)
        allocation = ctx.results.get("allocation", subject.id) or {}
        weights = [h["weight"] for h in allocation.get("top_holdings", [])]
        buys = [t for t in trades if t.kind == "buy"]
        recurring = sum(1 for t in buys if (ctx.results.get("importance", t.id) or {}).get("recurring"))
        sells = sum(1 for t in trades if t.kind == "sell")
        return RiskStyle(
            months_of_history=round(months, 1),
            trades_per_month=round(len(trades) / months, 1),
            distinct_symbols=len({t.symbol for t in trades}),
            top1_weight=weights[0] if weights else None,
            top5_weight=round(sum(weights[:5]), 4) if weights else None,
            short_trades=sum(1 for t in trades if t.kind == "short"),
            recurring_share=round(recurring / len(buys), 3) if buys else 0.0,
            sells_to_buys=round(sells / len(buys), 2) if buys else 0.0,
        )

    def summarize(self, subject: Portfolio, result: dict, ctx: Context) -> str | None:
        top1 = f"{result['top1_weight']:.0%}" if result["top1_weight"] is not None else "n/a"
        top5 = f"{result['top5_weight']:.0%}" if result["top5_weight"] is not None else "n/a"
        return (
            f"{result['months_of_history']} months of history, {result['trades_per_month']} trades a month across "
            f"{result['distinct_symbols']} symbols. Largest holding {top1}, top five {top5}. "
            f"{result['short_trades']} short sales. {result['recurring_share']:.0%} of buys look recurring. "
            f"{result['sells_to_buys']} sells per buy."
        )

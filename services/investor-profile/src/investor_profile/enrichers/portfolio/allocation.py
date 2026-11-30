"""What the investor holds now: by fund vs single stock, sector or fund category, and largest positions."""

from collections import defaultdict
from datetime import timedelta

from pydantic import BaseModel

from ...models import Portfolio
from ..base import Context, Enricher, Level, register


class Allocation(BaseModel):
    total_value: float
    by_kind: dict[str, float]  # etf / stock / fund / unknown -> weight
    by_group: dict[str, float]  # sector for stocks, fund category for funds -> weight
    top_holdings: list[dict]  # symbol, name, weight


@register
class AllocationEnricher(Enricher):
    name = "allocation"
    level = Level.PORTFOLIO

    def fingerprint_extra(self, subject: Portfolio, ctx: Context) -> str:
        return ctx.as_of.isoformat()  # prices move, so recompute daily

    def run(self, subject: Portfolio, ctx: Context) -> Allocation:
        values: dict[str, float] = {}
        for position in subject.positions:
            quantity = position.quantity
            if quantity <= 1e-6:
                continue
            frame = ctx.prices.daily(position.symbol, ctx.as_of - timedelta(days=10), ctx.as_of)
            if frame.empty:
                continue
            values[position.symbol] = quantity * float(frame["close"].iloc[-1])
        total = sum(values.values())
        by_kind: dict[str, float] = defaultdict(float)
        by_group: dict[str, float] = defaultdict(float)
        holdings = []
        for symbol, value in sorted(values.items(), key=lambda kv: -kv[1]):
            weight = value / total if total else 0.0
            info = ctx.prices.instrument(symbol)
            by_kind[info.kind] += weight
            by_group[info.sector or info.category or "Other"] += weight
            holdings.append({"symbol": symbol, "name": info.name, "weight": round(weight, 4)})
        return Allocation(
            total_value=round(total, 2),
            by_kind={k: round(v, 4) for k, v in by_kind.items()},
            by_group={k: round(v, 4) for k, v in sorted(by_group.items(), key=lambda kv: -kv[1])},
            top_holdings=holdings[:10],
        )

    def summarize(self, subject: Portfolio, result: dict, ctx: Context) -> str | None:
        if not result["top_holdings"]:
            return None
        kinds = ", ".join(f"{k} {v:.0%}" for k, v in result["by_kind"].items())
        groups = ", ".join(f"{k} {v:.0%}" for k, v in list(result["by_group"].items())[:8])
        top = ", ".join(f"{h['symbol']} ({h['name'] or ''}) {h['weight']:.0%}" for h in result["top_holdings"][:8])
        return f"Current holdings by type: {kinds}. By sector or fund category: {groups}. Largest: {top}."

"""Which triggers the investor acts on, and how those trades turned out."""

import statistics
from collections import defaultdict

from pydantic import BaseModel

from ...models import Portfolio
from ..base import Context, Enricher, Level, register


class TriggerPatterns(BaseModel):
    explained_trades: int
    by_trigger: dict[str, dict]  # trigger type -> {count, avg_excess_20d}


@register
class TriggerPatternsEnricher(Enricher):
    name = "trigger_patterns"
    level = Level.PORTFOLIO
    depends_on = ("news_trigger", "outcome")

    def run(self, subject: Portfolio, ctx: Context) -> TriggerPatterns:
        groups: dict[str, list[float | None]] = defaultdict(list)
        for trade_id, trigger in ctx.results.all("news_trigger").items():
            if "trigger_type" not in trigger:
                continue
            outcome = ctx.results.get("outcome", trade_id) or {}
            groups[trigger["trigger_type"]].append(outcome.get("excess_20d"))
        by_trigger = {}
        for trigger_type, outcomes in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            known = [o for o in outcomes if o is not None]
            by_trigger[trigger_type] = {
                "count": len(outcomes),
                "avg_excess_20d": round(statistics.mean(known), 4) if known else None,
            }
        return TriggerPatterns(explained_trades=sum(len(v) for v in groups.values()), by_trigger=by_trigger)

    def summarize(self, subject: Portfolio, result: dict, ctx: Context) -> str | None:
        if not result["explained_trades"]:
            return None
        parts = [
            f"{k} {v['count']}x" + (f" (avg {v['avg_excess_20d'] * 100:+.1f}% vs SPY after 20d)"
                                    if v["avg_excess_20d"] is not None else "")
            for k, v in result["by_trigger"].items()
        ]  # fmt: skip
        return f"Likely triggers across {result['explained_trades']} key trades: " + ", ".join(parts) + "."

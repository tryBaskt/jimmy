"""
A 0-100 importance score per trade, and recurring-buy detection. Expensive enrichers (news_trigger) only run on
trades that score highly. Weights and thresholds can be tuned through Context.settings["importance"].
"""

import statistics
from collections import defaultdict

from pydantic import BaseModel

from ...models import Transaction
from ..base import Context, Enricher, Level, register

DEFAULT_WEIGHTS = {
    "large": 30,  # trade is over `large_share` of the account
    "first_time": 25,  # first ever trade in this symbol
    "unusual_direction": 20,  # short, cover, or selling the whole position
    "big_move_before": 20,  # prior 5-day move over 2 standard deviations
    "near_earnings": 15,  # within 3 days of earnings
    "big_result": 15,  # 20-day excess return beyond 10%
    "cluster": 10,  # 3+ trades in the symbol within 5 days
    "recurring": -40,
    "small": -20,  # under 0.5% of the account
}


class Importance(BaseModel):
    score: int
    reasons: list[str]
    recurring: bool
    account_share: float | None


def _account_sizes(ctx: Context) -> dict[str, float]:
    """Proxy for account size at each trade: net money deposited so far (deposits minus withdrawals and transfers)."""
    sizes: dict[str, float] = {}
    net = 0.0
    for t in ctx.portfolio.transactions:
        if t.kind in ("deposit", "withdrawal", "transfer"):
            net += t.amount
        if t.is_trade:
            sizes[t.id] = max(net, 1.0)
    return sizes


def _recurring(ctx: Context) -> set[str]:
    """Buys of the same symbol at a similar amount and a regular interval (3+ times) look like an automatic plan."""
    by_symbol: dict[str, list[Transaction]] = defaultdict(list)
    for t in ctx.portfolio.trades:
        if t.kind == "buy" and t.symbol:
            by_symbol[t.symbol].append(t)
    recurring: set[str] = set()
    for buys in by_symbol.values():
        if len(buys) < 3:
            continue
        median = statistics.median(abs(t.amount) for t in buys)
        similar = [t for t in buys if median and abs(abs(t.amount) - median) <= 0.2 * median]
        if len(similar) < 3:
            continue
        gaps = [(b.day - a.day).days for a, b in zip(similar, similar[1:], strict=False) if (b.day - a.day).days > 0]
        if len(gaps) >= 2 and statistics.mean(gaps) <= 45 and statistics.pstdev(gaps) <= 0.5 * statistics.mean(gaps):
            recurring.update(t.id for t in similar)
    return recurring


@register
class ImportanceEnricher(Enricher):
    name = "importance"
    level = Level.TRADE
    depends_on = ("price_setup", "outcome", "earnings_proximity")

    def facts(self, ctx: Context) -> tuple[dict, set, dict]:
        """Account sizes, recurring buys and first trade per symbol; computed once per run and kept on the context."""
        cached = getattr(ctx, "_importance_facts", None)
        if cached is None:
            first: dict[str, str] = {}
            for t in ctx.portfolio.trades:
                first.setdefault(t.symbol or "", t.id)
            cached = (_account_sizes(ctx), _recurring(ctx), first)
            ctx._importance_facts = cached  # type: ignore[attr-defined]
        return cached

    def fingerprint_extra(self, subject: Transaction, ctx: Context) -> str:
        sizes, recurring, first = self.facts(ctx)
        return f"{round(sizes.get(subject.id, 1.0), -2)}|{subject.id in recurring}|{first.get(subject.symbol or '')}"

    def run(self, subject: Transaction, ctx: Context) -> Importance:
        weights = {**DEFAULT_WEIGHTS, **ctx.config(self.name).get("weights", {})}
        sizes, recurring, first = self.facts(ctx)
        share = abs(subject.amount) / sizes.get(subject.id, 1.0)
        setup = ctx.results.get("price_setup", subject.id) or {}
        outcome = ctx.results.get("outcome", subject.id) or {}
        earnings = ctx.results.get("earnings_proximity", subject.id) or {}
        position = ctx.position(subject.symbol or "")

        reasons: list[str] = []
        score = 0

        def add(key: str, label: str) -> None:
            nonlocal score
            score += weights[key]
            reasons.append(label)

        if share > 0.05:
            add("large", f"{share:.0%} of the account")
        elif share < 0.005:
            add("small", "very small")
        if first.get(subject.symbol or "") == subject.id:
            add("first_time", "first trade in this symbol")
        if subject.kind in ("short", "cover"):
            add("unusual_direction", subject.kind)
        elif subject.kind == "sell" and position and position.quantity <= 1e-6 and position.lots:
            last_close = max((lot.close_day for lot in position.closed_lots if lot.close_day), default=None)
            if last_close == subject.day:
                add("unusual_direction", "closed the whole position")
        if abs(setup.get("move_z") or 0) > 2:
            add("big_move_before", "big move just before")
        days = [d for d in (earnings.get("days_since_earnings"), earnings.get("days_to_earnings")) if d is not None]
        if days and min(days) <= 3:
            add("near_earnings", "near earnings")
        if abs(outcome.get("excess_20d") or 0) > 0.10:
            add("big_result", "big move afterwards")
        nearby = [
            t for t in ctx.portfolio.trades if t.symbol == subject.symbol and abs((t.day - subject.day).days) <= 5
        ]
        if len(nearby) >= 3:
            add("cluster", "one of several trades within days")
        is_recurring = subject.id in recurring
        if is_recurring:
            add("recurring", "recurring buy")
        return Importance(score=max(0, min(100, score)), reasons=reasons, recurring=is_recurring, account_share=share)

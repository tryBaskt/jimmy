"""How the investor handles one position: averaging down, adding to winners, selling winners or losers, holding time."""

import statistics

from pydantic import BaseModel

from ...models import Position
from ..base import Context, Enricher, Level, register


class LotBehavior(BaseModel):
    buys: int
    sells: int
    averaged_down: int  # buys below the price of lots still held
    added_to_winners: int  # buys above the price of lots still held
    closed_lots: int
    winning_closed_lots: int
    median_holding_days: float | None
    realized_pnl: float | None
    still_held: float


@register
class LotBehaviorEnricher(Enricher):
    name = "lot_behavior"
    level = Level.POSITION

    def run(self, subject: Position, ctx: Context) -> LotBehavior:
        long_lots = sorted((lot for lot in subject.lots if lot.side == "long" and lot.open_day),
                           key=lambda lot: lot.open_day)  # fmt: skip
        averaged_down = added_to_winners = 0
        for i, lot in enumerate(long_lots):
            held_before = [
                o for o in long_lots[:i] if o.open_price and (o.close_day is None or o.close_day > lot.open_day)
            ]
            if held_before and lot.open_price:
                reference = statistics.mean(o.open_price for o in held_before)
                if lot.open_price < reference * 0.98:
                    averaged_down += 1
                elif lot.open_price > reference * 1.02:
                    added_to_winners += 1
        closed = [lot for lot in subject.closed_lots if lot.pnl is not None]
        holding = [lot.holding_days for lot in closed if lot.holding_days is not None]
        trades = [ctx.trade(i) for i in subject.trade_ids]
        return LotBehavior(
            buys=sum(1 for t in trades if t and t.kind in ("buy", "short")),
            sells=sum(1 for t in trades if t and t.kind in ("sell", "cover")),
            averaged_down=averaged_down,
            added_to_winners=added_to_winners,
            closed_lots=len(closed),
            winning_closed_lots=sum(1 for lot in closed if (lot.pnl or 0) > 0),
            median_holding_days=statistics.median(holding) if holding else None,
            realized_pnl=round(sum(lot.pnl or 0 for lot in closed), 2) if closed else None,
            still_held=round(subject.quantity, 6),
        )

    def summarize(self, subject: Position, result: dict, ctx: Context) -> str | None:
        if result["buys"] + result["sells"] < 3:
            return None
        parts = [f"{subject.symbol}: {result['buys']} buys, {result['sells']} sells"]
        if result["averaged_down"] or result["added_to_winners"]:
            parts.append(f"averaged down {result['averaged_down']}x, added to winners {result['added_to_winners']}x")
        if result["closed_lots"]:
            parts.append(
                f"{result['winning_closed_lots']}/{result['closed_lots']} closed lots profitable, "
                f"median hold {result['median_holding_days']:.0f} days"
            )
        parts.append("still held" if result["still_held"] > 1e-6 else "fully sold")
        return "; ".join(parts) + "."

"""Builds lots and positions from trades, matching sells to buys first-in, first-out (FIFO)."""

from collections import defaultdict

from .models import Lot, Position, Transaction

EPSILON = 1e-6


def build_lots(transactions: list[Transaction]) -> list[Lot]:
    """
    One lot per buy (or short). A partial sale splits the lot into a closed part and an open part.
    A sale with no matching buy produces a closed lot with no open day: shares bought before the earliest document.
    """
    lots: list[Lot] = []
    open_lots: dict[tuple[str, str], list[Lot]] = defaultdict(list)  # (symbol, side) -> FIFO queue

    for t in transactions:
        if not t.is_trade or not t.symbol or not t.quantity:
            continue
        price = t.price if t.price is not None else abs(t.amount) / t.quantity

        if t.kind in ("buy", "short"):
            side = "long" if t.kind == "buy" else "short"
            lot = Lot(symbol=t.symbol, side=side, quantity=t.quantity, open_day=t.day, open_price=price,
                      open_txn_id=t.id)  # fmt: skip
            open_lots[(t.symbol, side)].append(lot)
            lots.append(lot)
            continue

        side = "long" if t.kind == "sell" else "short"  # sell closes long lots; cover closes short lots
        queue = open_lots[(t.symbol, side)]
        remaining = t.quantity
        while remaining > EPSILON and queue:
            lot = queue[0]
            if lot.quantity > remaining + EPSILON:
                closed = lot.model_copy(update={"quantity": remaining})
                lot.quantity -= remaining
                lots.append(closed)
            else:
                closed = queue.pop(0)
            closed.close_day, closed.close_price, closed.close_txn_id = t.day, price, t.id
            remaining -= closed.quantity
        if remaining > EPSILON:
            lots.append(
                Lot(symbol=t.symbol, side=side, quantity=remaining, open_day=None, open_price=None, open_txn_id=None,
                    close_day=t.day, close_price=price, close_txn_id=t.id)
            )  # fmt: skip

    return [lot for lot in lots if lot.quantity > EPSILON]


def build_positions(transactions: list[Transaction], lots: list[Lot]) -> list[Position]:
    positions: dict[str, Position] = {}
    for t in transactions:
        if t.is_trade and t.symbol:
            positions.setdefault(t.symbol, Position(symbol=t.symbol)).trade_ids.append(t.id)
    for lot in lots:
        positions.setdefault(lot.symbol, Position(symbol=lot.symbol)).lots.append(lot)
    return sorted(positions.values(), key=lambda p: p.symbol)

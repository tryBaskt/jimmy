"""The service's data model. Every parser produces these; every later step consumes them."""

import hashlib
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

Kind = Literal[
    "buy", "sell", "short", "cover",           # trades
    "dividend", "interest", "lending",         # income
    "deposit", "withdrawal", "transfer",       # cash flows
    "fee", "adjustment", "cancel", "other",
]  # fmt: skip

TRADE_KINDS: frozenset[str] = frozenset({"buy", "sell", "short", "cover"})


class Transaction(BaseModel):
    id: str = ""
    document_id: str = ""
    day: date
    settle_day: date | None = None
    symbol: str | None = None
    description: str = ""
    code: str = ""  # the broker's own code, e.g. Robinhood "Buy", "SLIP"
    kind: Kind = "other"
    quantity: float | None = None
    price: float | None = None
    amount: float = 0.0  # signed cash effect: negative = cash out

    def model_post_init(self, _context: object) -> None:
        if not self.id:
            raw = "|".join(
                str(v)
                for v in (self.document_id, self.day, self.symbol, self.code, self.quantity, self.price, self.amount)
            )
            self.id = "t_" + hashlib.sha256(f"{raw}|{self.description}".encode()).hexdigest()[:16]

    @property
    def is_trade(self) -> bool:
        return self.kind in TRADE_KINDS


class Holding(BaseModel):
    symbol: str
    quantity: float
    price: float | None = None
    market_value: float | None = None


class Snapshot(BaseModel):
    """Account state at a point in time, from a statement."""

    day: date
    holdings: list[Holding] = []
    cash: float | None = None
    portfolio_value: float | None = None


class ParsedDocument(BaseModel):
    parser: str
    transactions: list[Transaction] = []
    snapshots: list[Snapshot] = []
    period_start: date | None = None
    period_end: date | None = None


class Lot(BaseModel):
    """Shares opened by one trade. Long lots are bought then sold; short lots are sold short then covered."""

    symbol: str
    side: Literal["long", "short"]
    quantity: float
    open_day: date | None  # None: opened before the earliest document (basis unknown)
    open_price: float | None
    open_txn_id: str | None
    close_day: date | None = None
    close_price: float | None = None
    close_txn_id: str | None = None

    @property
    def is_open(self) -> bool:
        return self.close_day is None

    @property
    def pnl(self) -> float | None:
        if self.close_price is None or self.open_price is None:
            return None
        sign = 1 if self.side == "long" else -1
        return sign * (self.close_price - self.open_price) * self.quantity

    @property
    def return_pct(self) -> float | None:
        if self.close_price is None or not self.open_price:
            return None
        sign = 1 if self.side == "long" else -1
        return sign * (self.close_price / self.open_price - 1)

    @property
    def holding_days(self) -> int | None:
        if self.close_day is None or self.open_day is None:
            return None
        return (self.close_day - self.open_day).days


class Position(BaseModel):
    """Everything done in one symbol: its trades and the lots they opened and closed. Not stored; built from lots."""

    symbol: str
    trade_ids: list[str] = []
    lots: list[Lot] = []

    @property
    def id(self) -> str:
        return self.symbol

    @property
    def open_lots(self) -> list[Lot]:
        return [lot for lot in self.lots if lot.is_open]

    @property
    def closed_lots(self) -> list[Lot]:
        return [lot for lot in self.lots if not lot.is_open]

    @property
    def quantity(self) -> float:
        return sum(lot.quantity * (1 if lot.side == "long" else -1) for lot in self.open_lots)


class Portfolio(BaseModel):
    """The whole account: the subject of portfolio-level enrichers."""

    id: str = "portfolio"
    transactions: list[Transaction] = Field(default_factory=list)
    positions: list[Position] = Field(default_factory=list)
    snapshots: list[Snapshot] = Field(default_factory=list)

    @property
    def trades(self) -> list[Transaction]:
        return [t for t in self.transactions if t.is_trade]

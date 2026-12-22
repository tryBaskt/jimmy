"""Everything that is arithmetic, so that no model has to do it: weights, exposures, and which changes are meaningful.

One statement is enough. It lists the closing positions and the month's trades, so what was held at the start can be worked
out from those, at closing prices.
"""

from collections import defaultdict
from dataclasses import dataclass, field

from api.portfolios.statement import SIGNS, Statement, key, number

# In percent of the portfolio
MEANINGFUL_NEW_OR_EXIT = 2
MEANINGFUL_CHANGE = 2

TRADES = ("BUY", "SELL", "CANCELLATION")
TINY = 0.001


@dataclass
class Trade:
    date: str
    action: str  # Bought, Sold, or Cancelled
    symbol: str
    name: str
    price: str
    weight_pct: float
    page: int


@dataclass
class Holding:
    symbol: str
    name: str
    quantity: float = 0
    value: float = 0
    page: int = 0
    net_quantity: float = 0  # everything that came in during the month, less what went out
    net_bought: float = 0  # in dollars, only from trades
    last_price: float = 0
    trades: list[Trade] = field(default_factory=list)
    opening_value: float = 0  # at closing prices
    before_pct: float = 0
    after_pct: float = 0


@dataclass
class Change:
    symbol: str
    name: str
    kind: str  # NEW, EXIT, ADDED, or REDUCED
    before_pct: float
    after_pct: float
    moved_pct: float  # by trading, beyond its share of any money added or taken out
    trades: list[Trade]


@dataclass
class Month:
    holdings: list[Holding]  # at the end of the month, largest first
    trades: list[Trade]
    changes: list[Change]  # the meaningful ones, largest first
    opening_total: float | None
    closing_total: float
    cash: float
    money_added: float
    bought: float
    sold: float


def month(statement: Statement) -> Month:
    """All the statement's accounts together."""
    accounts = statement.accounts
    cash = sum(number(a.cash) or 0 for a in accounts)
    values = sum(number(p.market_value) or 0 for a in accounts for p in a.positions)
    closing_total = sum(number(a.closing_value) or 0 for a in accounts) or values + cash
    openings = [number(a.opening_value) for a in accounts]
    opening_total = None if None in openings else sum(openings)

    found: dict[str, Holding] = {}
    trades, money_added, bought, sold = [], 0.0, 0.0, 0.0
    for account in accounts:
        for position in account.positions:
            holding = found.setdefault(key(position), Holding(key(position), position.name))
            holding.quantity += number(position.quantity) or 0
            holding.value += number(position.market_value) or 0
            holding.page = holding.page or position.page
        for row in account.activity:
            amount = abs(number(row.amount) or 0)
            if row.kind in ("DEPOSIT", "WITHDRAWAL"):
                money_added += amount if row.kind == "DEPOSIT" else -amount
            if row.securities == "NONE":
                continue
            holding = found.setdefault(key(row), Holding(key(row), row.name))
            sign, quantity = SIGNS[row.securities], abs(number(row.quantity) or 0)
            holding.net_quantity += sign * quantity
            holding.last_price = number(row.price) or (amount / quantity if quantity else 0) or holding.last_price
            if row.kind in TRADES:
                holding.net_bought += sign * amount
                if row.kind == "BUY":
                    bought += amount
                elif row.kind == "SELL":
                    sold += amount
                elif sign < 0:
                    bought -= amount
                else:
                    sold -= amount
                action = {"BUY": "Bought", "SELL": "Sold"}.get(row.kind, "Cancelled")
                weight = _pct(amount, closing_total)
                trade = Trade(row.date, action, holding.symbol, holding.name, row.price, weight, row.page)
                holding.trades.append(trade)
                trades.append(trade)

    for holding in found.values():
        price = holding.value / holding.quantity if holding.quantity > TINY else holding.last_price
        holding.opening_value = max(0, holding.quantity - holding.net_quantity) * price
    opening_at_closing_prices = sum(h.opening_value for h in found.values()) + max(0, cash)
    for holding in found.values():
        holding.before_pct = _pct(holding.opening_value, opening_at_closing_prices)
        holding.after_pct = _pct(holding.value, closing_total)

    held = [h for h in found.values() if abs(h.quantity) > TINY or h.value]
    return Month(
        holdings=sorted(held, key=lambda h: -h.value),
        trades=trades,
        changes=_meaningful(found.values(), closing_total),
        opening_total=opening_total,
        closing_total=closing_total,
        cash=cash,
        money_added=money_added,
        bought=max(0, bought),
        sold=max(0, sold),
    )


def _meaningful(holdings, closing_total: float) -> list[Change]:
    flow = sum(h.net_bought for h in holdings)
    changes = []
    for h in holdings:
        opening = h.quantity - h.net_quantity
        if not h.trades or (abs(opening) < TINY and abs(h.quantity) < TINY):  # bought and sold in the same month
            continue
        # Its share of the money added is what it would have got if the user changed nothing
        moved = _pct(h.net_bought - flow * h.before_pct / 100, closing_total)
        if opening < TINY or h.quantity < TINY:
            kind, moved = ("NEW", h.after_pct) if opening < TINY else ("EXIT", h.before_pct)
            enough = MEANINGFUL_NEW_OR_EXIT
        else:
            kind, enough = ("ADDED" if moved > 0 else "REDUCED"), MEANINGFUL_CHANGE
        if abs(moved) >= enough:
            changes.append(Change(h.symbol, h.name, kind, h.before_pct, h.after_pct, abs(moved), h.trades))
    return sorted(changes, key=lambda change: -change.moved_pct)


def numbers(month: Month, about: dict[str, dict], weights_before: dict[str, float] | None) -> dict[str, str]:
    """The month's numbers, by a name that explains itself. No dollar amounts.

    `weights_before` is each holding's weight at the end of the month before, if that's known."""
    total, holdings = month.closing_total, month.holdings
    answer = {"Number of holdings": str(len(holdings))}
    if holdings:
        answer["Largest holding"] = f"{holdings[0].symbol}, {_show(holdings[0].after_pct)}"
        answer["Largest 5 holdings"] = _show(sum(h.after_pct for h in holdings[:5]))

    mix, regions, sectors, sizes, kinds = (defaultdict(float) for _ in range(5))
    mix["CASH"] += _pct(month.cash, total)
    stocks = 0.0
    for h in holdings:
        what = about.get(h.symbol, {})
        mix[what.get("asset_class", "UNKNOWN")] += h.after_pct
        if what.get("kind") in ("ETF", "FUND"):
            kinds["Held through funds"] += h.after_pct
        if what.get("direction") == "INVERSE" or what.get("leverage", 1) > 1:
            kinds["In inverse or leveraged funds"] += h.after_pct
        if what.get("asset_class") == "EQUITY":
            stocks += h.after_pct
            sizes[what["company_size"]] += h.after_pct
            for parts, group in ((what["regions"], regions), (what["sectors"], sectors)):
                known = 0
                for part in parts:
                    pct = min(max(part["pct"], 0), 100 - known)
                    known += pct
                    group[part["name"]] += h.after_pct * pct / 100
                group["not known"] += h.after_pct * (100 - known) / 100
    for name, group in {
        "Assets": mix,
        "Stocks by region": regions,
        "Stocks by sector": sectors,
        "Stocks by company size": sizes,
    }.items():
        for part, weight in sorted(group.items(), key=lambda item: -item[1]):
            share = weight if group is mix else _pct(weight, stocks)
            if share >= 0.5:
                answer[f"{name}: {part.replace('_', ' ').lower()}"] = _show(share)
    answer |= {name: _show(weight) for name, weight in kinds.items()}

    answer["Bought in the month, as a share of the portfolio"] = _show(_pct(month.bought, total))
    answer["Sold in the month, as a share of the portfolio"] = _show(_pct(month.sold, total))
    answer["Turnover in the month (the smaller of the two)"] = _show(_pct(min(month.bought, month.sold), total))
    answer["Money added in the month, as a share of the portfolio"] = _show(_pct(month.money_added, total))
    if month.opening_total:
        gain = month.closing_total - month.opening_total - month.money_added
        answer["Return in the month"] = _show(_pct(gain, month.opening_total))
        if weights_before is not None:
            answer |= _drivers(month, weights_before)
    return answer


def _drivers(month: Month, weights_before: dict[str, float]) -> dict[str, str]:
    """What each holding added to the month's return."""
    before = {symbol: weight * month.opening_total / 100 for symbol, weight in weights_before.items()}
    gains = {
        h.symbol: _pct(h.value - h.net_bought - before.get(h.symbol, 0), month.opening_total) for h in month.holdings
    }
    ranked = sorted(gains.items(), key=lambda item: -item[1])
    best = [item for item in ranked[:3] if item[1] >= 0.05]
    worst = [item for item in ranked[-3:] if item[1] <= -0.05]
    return {f"Added to the month's return by {symbol}": f"{gain:+.1f} points" for symbol, gain in best + worst}


def _pct(part: float, whole: float) -> float:
    return round(100 * part / whole, 2) if whole else 0


def _show(pct: float) -> str:
    return f"{pct:.1f}".removesuffix(".0") + "%"

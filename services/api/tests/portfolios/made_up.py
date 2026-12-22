"""Made-up statements, as a model reads them."""

ABOUT = {
    "known": True,
    "what_it_is": "A fund.",
    "kind": "ETF",
    "asset_class": "EQUITY",
    "regions": [{"name": "US", "pct": 100}],
    "sectors": [{"name": "ENERGY", "pct": 60}],
    "company_size": "LARGE",
    "styles": [],
    "direction": "LONG",
    "leverage": 1,
    "currency": "USD",
    "driven_by": ["Oil prices"],
}


def position(symbol, quantity, value, page=2):
    return {
        "symbol": symbol,
        "name": f"{symbol} fund",
        "quantity": str(quantity),
        "price": str(value / quantity),
        "market_value": f"{value:,.2f}",
        "on_loan": False,
        "page": page,
    }


def trade(kind, symbol, quantity, amount, date="2026-10-08", securities=None):
    return {
        "date": date,
        "kind": kind,
        "label": "",
        "symbol": symbol,
        "name": f"{symbol} fund",
        "securities": securities or ("OUT" if kind == "SELL" else "IN"),
        "quantity": str(quantity),
        "price": str(amount / quantity),
        "amount": str(amount),
        "page": 3,
    }


def account(month, positions, activity=(), cash=0, opening=10_000, closing=None):
    values = sum(float(p["market_value"].replace(",", "")) for p in positions)
    return {
        "period_start": f"{month}-01",
        "period_end": f"{month}-28",
        "opening_value": str(opening),
        "closing_value": str(closing or values + cash),
        "cash": str(cash),
        "positions": positions,
        "activity": list(activity),
    }


SEPTEMBER = [account("2026-09", [position("OIL", 50, 5_000), position("AIR", 50, 5_000)])]
# All of AIR became GOLD
OCTOBER = [
    account(
        "2026-10",
        [position("OIL", 50, 5_000), position("GOLD", 10, 5_000)],
        [trade("SELL", "AIR", 50, 5_000), trade("BUY", "GOLD", 10, 5_000, "2026-10-10")],
    )
]

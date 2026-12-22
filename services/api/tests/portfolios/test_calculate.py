import httpx
import pytest
from made_up import ABOUT, OCTOBER, SEPTEMBER, account, position, trade

from api.portfolios import calculate, statement
from jimmy_common import plugins
from jimmy_common.plugins import bigdata as bigdata_plugin


def month(*accounts):
    return calculate.month(statement.Statement(accounts=accounts))


def test_new_positions_and_exits():
    changes = month(*OCTOBER).changes
    assert {(c.symbol, c.kind, c.before_pct, c.after_pct) for c in changes} == {
        ("AIR", "EXIT", 50, 0),
        ("GOLD", "NEW", 0, 50),
    }


def test_a_deposit_spread_over_everything_is_not_a_change():
    held = [position("OIL", 60, 6_000), position("AIR", 60, 6_000)]
    bought = [trade("BUY", "OIL", 10, 1_000), trade("BUY", "AIR", 10, 1_000)]
    assert month(account("2026-10", held, bought)).changes == []


def test_adding_and_reducing():
    held = [position("OIL", 70, 7_000), position("AIR", 30, 3_000)]
    moved = [trade("BUY", "OIL", 20, 2_000), trade("SELL", "AIR", 20, 2_000)]
    changes = month(account("2026-10", held, moved)).changes
    assert {(c.symbol, c.kind, c.before_pct, c.after_pct, c.moved_pct) for c in changes} == {
        ("OIL", "ADDED", 50, 70, 20),
        ("AIR", "REDUCED", 50, 30, 20),
    }


def test_small_and_reversed_trades_do_not_count():
    held = [position("OIL", 99, 9_900), position("GOLD", 1, 100)]
    activity = [
        trade("BUY", "GOLD", 1, 100),  # 1% of the portfolio
        trade("BUY", "OIL", 20, 2_000),
        trade("CANCELLATION", "OIL", 20, 2_000, securities="OUT"),
        trade("BUY", "AIR", 5, 500),  # bought and sold in the same month
        trade("SELL", "AIR", 5, 500),
    ]
    found = month(account("2026-10", held, activity))
    assert found.changes == []
    assert found.bought == 600


def test_reinvested_dividends_do_not_count():
    held = [position("OIL", 50, 5_000), position("AIR", 50, 5_000)]
    assert month(account("2026-10", held, [trade("REINVESTMENT", "OIL", 5, 500)])).changes == []


def test_accounts_are_put_together():
    found = month(*OCTOBER, account("2026-10", [position("OIL", 100, 10_000)]))
    assert [(h.symbol, h.after_pct) for h in found.holdings] == [("OIL", 75), ("GOLD", 25)]


def test_numbers():
    about = {"OIL": ABOUT, "GOLD": {**ABOUT, "asset_class": "COMMODITY"}}
    numbers = calculate.numbers(month(*OCTOBER), about, None, False)
    assert numbers == {
        "Number of holdings": "2",
        "Largest holding": "OIL, 50%",
        "Largest 5 holdings": "100%",
        "Assets: equity": "50%",
        "Assets: commodity": "50%",
        "Stocks by region: us": "100%",
        "Stocks by sector: energy": "60%",
        "Stocks by sector: not known": "40%",
        "Stocks by company size: large": "100%",
        "Held through funds": "100%",
        "Bought in the month, as a share of the portfolio": "50%",
        "Sold in the month, as a share of the portfolio": "50%",
        "Turnover in the month (the smaller of the two)": "50%",
        "Money added in the month, as a share of the portfolio": "0%",
        "Return in the month": "0%",
    }


def test_problems():
    find = lambda *accounts: statement.find_problems(statement.Statement(accounts=accounts))
    assert find(*SEPTEMBER, *OCTOBER) == []
    held = [position("OIL", 50, 5_000)]
    assert find(account("2026-10", held, closing=4_000)) == ["the positions are $1,000 over the total"]
    assert find(account("2026-10", held, [trade("BUY", "OIL", 60, 6_000)])) == [
        "more OIL was bought than is held at the end"
    ]


@pytest.mark.parametrize(
    ("text", "month"),
    [
        ("Printed 11/03/2026\n10/01/2026 to 10/31/2026", "2026-10"),
        ("Statement period: October 1 - October 31, 2026", "2026-10"),
        ("As of Sept 30, 2026", "2026-09"),
        ("2026-08-01 through 2026-08-31", "2026-08"),
        ("Matures 01/01/2099", None),
        ("No dates here", None),
    ],
)
def test_find_month(text, month):
    assert statement.find_month([text]) == month


def test_numbers_in_text():
    assert [statement.number(text) for text in ("$1,204.50", "(3)", "-3", "", "n/a")] == [1204.5, -3, -3, None, None]


@pytest.mark.parametrize(
    ("status", "text", "error"),
    [
        (401, "", plugins.KeyRejected),
        (429, "You've used up your credits.", plugins.OutOfCredit),
        (429, "Too many requests", plugins.RateLimited),
        (500, "", plugins.ProviderUnavailable),
        (200, "not json", plugins.ProviderUnavailable),
    ],
)
def test_search_errors(monkeypatch, status, text, error):
    from datetime import date

    monkeypatch.setattr(bigdata_plugin.httpx, "post", lambda *_, **__: httpx.Response(status, text=text))
    with pytest.raises(error):
        bigdata_plugin.search("key", "Gold", date(2026, 10, 1), date(2026, 10, 2))

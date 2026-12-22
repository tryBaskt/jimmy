"""What a model reads out of a statement, and the checks that it adds up. None of it is saved."""

import re
from collections import Counter
from datetime import date
from typing import Literal

from pydantic import BaseModel

# An empty string stands for anything the statement doesn't show. Models may only leave a few fields null.


class Position(BaseModel):
    symbol: str
    name: str
    quantity: str
    price: str
    market_value: str
    on_loan: bool
    page: int


class Activity(BaseModel):
    date: str
    kind: Literal[
        "BUY", "SELL", "REINVESTMENT", "DIVIDEND", "INTEREST", "FEE", "DEPOSIT", "WITHDRAWAL", "CANCELLATION", "OTHER"
    ]
    label: str
    symbol: str
    name: str
    securities: Literal["IN", "OUT", "NONE"]
    quantity: str
    price: str
    amount: str
    page: int


class Account(BaseModel):
    period_start: str
    period_end: str
    opening_value: str
    closing_value: str
    cash: str
    positions: list[Position]
    activity: list[Activity]


class Statement(BaseModel):
    accounts: list[Account]


SIGNS = {"IN": 1, "OUT": -1, "NONE": 0}


def number(text: str) -> float | None:
    """The model was told to return digits only, but sometimes leaves a sign or comma in."""
    digits = re.sub(r"[$,\s]", "", text)
    negative = digits.startswith(("-", "(")) or digits.endswith("-")
    try:
        value = float(digits.strip("-()"))
    except ValueError:
        return None
    return -value if negative else value


def find_problems(statement: Statement) -> list[str]:
    """What doesn't add up, written for the user."""
    problems = []
    for account in statement.accounts:
        total = number(account.closing_value)
        found = sum(number(p.market_value) or 0 for p in account.positions) + (number(account.cash) or 0)
        if total is None:
            problems.append("the total value is missing")
        elif abs(total - found) > max(1, abs(total) * 0.0005):
            problems.append(
                f"the positions are ${abs(total - found):,.0f} {'short of' if found < total else 'over'} the total"
            )

        held, bought = Counter(), Counter()
        for position in account.positions:
            held[key(position)] += number(position.quantity) or 0
        for row in account.activity:
            bought[key(row)] += SIGNS[row.securities] * (number(row.quantity) or 0)
        for symbol, quantity in bought.items():
            if held[symbol] >= 0 and quantity - held[symbol] > max(0.001, held[symbol] * 0.0001):
                problems.append(f"more {symbol} was bought than is held at the end")
    return problems


def key(row: Position | Activity) -> str:
    """Some securities, such as bonds, have no symbol."""
    return row.symbol.strip().upper() or row.name.strip()


def month_of(statement: Statement) -> str | None:
    """The month the statement ends in, such as 2026-10."""
    ends = [account.period_end[:7] for account in statement.accounts if _is_date(account.period_end)]
    return max(ends, default=None)


def _is_date(text: str) -> bool:
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


NAMES = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
DATE = r"(?:\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2}|[A-Z][a-z]{2,8}\.? \d{1,2},? \d{4})"
PERIOD = re.compile(rf"(?:{DATE}|[A-Z][a-z]{{2,8}}\.? \d{{1,2}})\s*(?:to|through|-|–|—)\s*({DATE})")


def find_month(pages: list[str]) -> str | None:
    """A quick guess at the month from the first pages, to put several statements in order. Reading one corrects it."""
    text = "\n".join(pages[:3])
    dates = PERIOD.findall(text) or re.findall(DATE, text)
    months = [month for found in dates if (month := _month(found))]
    return max(months, default=None)


def _month(text: str) -> str | None:
    if match := re.fullmatch(r"(\d{1,2})/\d{1,2}/(\d{4})", text):
        month, year = int(match[1]), match[2]
    elif match := re.fullmatch(r"(\d{4})-(\d{2})-\d{2}", text):
        month, year = int(match[2]), match[1]
    else:
        name, year = text[:3].lower(), text[-4:]
        month = NAMES.index(name) + 1 if name in NAMES else 0
    found = f"{year}-{month:02}"
    return found if 1 <= month <= 12 and found <= f"{date.today():%Y-%m}" else None

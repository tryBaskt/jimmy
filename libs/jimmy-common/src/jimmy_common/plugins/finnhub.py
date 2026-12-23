"""Finnhub: company filings, financial statements, and earnings."""

import logging
from datetime import date, timedelta

import httpx

from jimmy_common.plugins.errors import KeyRejected, NotInPlan, ProviderUnavailable, RateLimited
from jimmy_common.plugins.tools import Tool

log = logging.getLogger(__name__)

URL = "https://finnhub.io/api/v1"
# The model reads all of what comes back, on the user's LLM key
MAX_FILINGS = 20
MAX_REPORTS = 2  # each has three full statements
DAYS_AHEAD = 120  # far enough for the next quarter's earnings


def key_check(api_key: str) -> tuple[str, dict[str, str]]:
    return f"{URL}/stock/profile2?symbol=AAPL", _headers(api_key)


def get_filings(
    api_key: str, symbol: str, form: str | None = None, start: str | None = None, end: str | None = None
) -> list[dict]:
    """The newest SEC filings. Like the other lookups, raises any of the errors in errors.py."""
    filings = _get(api_key, "/stock/filings", {"symbol": symbol, "form": form, "from": start, "to": end}, list)
    return [
        {"form": f.get("form"), "filed": _day(f, "filedDate"), "url": f.get("reportUrl") or f.get("filingUrl")}
        for f in _newest(filings, "filedDate")[:MAX_FILINGS]
    ]


def get_financials(
    api_key: str, symbol: str, frequency: str = "annual", start: str | None = None, end: str | None = None
) -> list[dict]:
    """The newest balance sheets, cash flows, and income statements, as the company reported them."""
    params = {"symbol": symbol, "freq": frequency, "from": start, "to": end}
    reports = _get(api_key, "/stock/financials-reported", params, dict).get("data") or []
    return [
        {
            "form": r.get("form"),
            "year": r.get("year"),
            "quarter": r.get("quarter"),
            "period_start": _day(r, "startDate"),
            "period_end": _day(r, "endDate"),
            "filed": _day(r, "filedDate"),
            "report": r.get("report"),
        }
        for r in _newest(reports, "endDate")[:MAX_REPORTS]
    ]


def get_earnings(api_key: str, symbol: str) -> dict:
    """Earnings per share against estimates for the last 4 quarters, and the next earnings dates."""
    past = _get(api_key, "/stock/earnings", {"symbol": symbol, "limit": 4}, list)
    today = date.today()
    window = {"symbol": symbol, "from": str(today), "to": str(today + timedelta(days=DAYS_AHEAD))}
    upcoming = _get(api_key, "/calendar/earnings", window, dict).get("earningsCalendar") or []
    return {"past": past, "upcoming": upcoming}


def _headers(api_key: str) -> dict[str, str]:
    return {"x-finnhub-token": api_key}


def _get(api_key: str, path: str, params: dict, expected: type) -> list | dict:
    params = {name: value for name, value in params.items() if value is not None}
    try:
        response = httpx.get(URL + path, params=params, headers=_headers(api_key), timeout=10)
    except httpx.HTTPError as error:
        log.warning("Could not reach Finnhub: %s", type(error).__name__)
        raise ProviderUnavailable from error
    if response.status_code == 401:
        raise KeyRejected
    if response.status_code == 403:
        raise NotInPlan
    if response.status_code == 429:
        raise RateLimited
    if response.status_code != 200:
        log.warning("Finnhub answered %s", response.status_code)
        raise ProviderUnavailable
    try:
        data = response.json()
    except ValueError as error:
        log.warning("Could not read what Finnhub sent")
        raise ProviderUnavailable from error
    if not isinstance(data, expected):
        log.warning("Finnhub sent a %s for %s", type(data).__name__, path)
        raise ProviderUnavailable
    return data


def _newest(rows: list[dict], field: str) -> list[dict]:
    return sorted(rows, key=lambda row: row.get(field) or "", reverse=True)


def _day(row: dict, field: str) -> str:
    return (row.get(field) or "")[:10]  # they come with a time, which is always midnight


def _parameters(**properties: dict) -> dict:
    # OpenAI wants every parameter to be required, so the ones that can be left out are null instead
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


_SYMBOL = {"type": "string", "description": "The stock's ticker, such as AAPL"}


def _date(meaning: str) -> dict:
    return {"type": ["string", "null"], "description": f"{meaning}, as YYYY-MM-DD. Null for no limit."}


TOOLS = [
    Tool(
        "get_filings",
        f"Lists a company's SEC filings, newest first, with a link to each. Gives at most {MAX_FILINGS}, so use the form "
        "and dates to find older ones. It doesn't give the text of a filing.",
        _parameters(
            symbol=_SYMBOL,
            form={"type": ["string", "null"], "description": "Such as 10-K, 10-Q, 8-K, or 4. Null for every form."},
            start=_date("Filed on or after"),
            end=_date("Filed on or before"),
        ),
        get_filings,
    ),
    Tool(
        "get_financials",
        "Gets a company's balance sheet (bs), cash flow (cf), and income statement (ic), as reported to the SEC. Gives "
        f"the newest {MAX_REPORTS} periods, so use the dates for older ones.",
        _parameters(
            symbol=_SYMBOL,
            frequency={"type": "string", "enum": ["annual", "quarterly"]},
            start=_date("Period ends on or after"),
            end=_date("Period ends on or before"),
        ),
        get_financials,
    ),
    Tool(
        "get_earnings",
        "Gets a company's earnings per share against analysts' estimates for the last 4 quarters, and the date and "
        "estimates of its next earnings report, if known.",
        _parameters(symbol=_SYMBOL),
        get_earnings,
    ),
]

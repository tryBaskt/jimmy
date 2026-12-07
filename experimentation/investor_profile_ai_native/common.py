"""The models and the market-data tools the profile agent can call (Yahoo Finance, Bigdata.com, Anthropic web search)."""

import os
import random
import time

import httpx
import pandas as pd
import yfinance as yf
from dotenv import load_dotenv
from langchain_anthropic import ChatAnthropic
from langchain_core.tools import tool

load_dotenv()

# Writes each uploaded document's ai_description.
describe_llm = ChatAnthropic(
    model="claude-sonnet-5-5",
    api_key=os.environ["ANT_API_KEY"],
    betas=["server-side-fallback-2026-07-01"],
    model_kwargs={"fallbacks": "default"},
)

# The investment profile agent and its research subagents. If Fable declines a request, the API reruns it on
# another model in the same call (server-side fallback) instead of failing the profile.
profile_llm = ChatAnthropic(
    model="claude-fable-5-2",
    api_key=os.environ["ANT_API_KEY"],
    betas=["server-side-fallback-2026-07-01"],
    model_kwargs={"fallbacks": "default"},
)

@tool
def get_ticker_info(ticker: str) -> dict:
    """What a ticker is: name, type (stock, ETF, fund), sector, industry, fund category and country. Yahoo Finance."""
    info = yf.Ticker(ticker).info or {}
    return {
        "ticker": ticker,
        "name": info.get("longName") or info.get("shortName"),
        "type": info.get("quoteType"),
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "category": info.get("category"),
        "country": info.get("country"),
        "summary": (info.get("longBusinessSummary") or "")[:600],
    }


@tool
def get_price_history(ticker: str, start: str, end: str) -> dict:
    """
    Daily closing prices for a ticker between start and end (YYYY-MM-DD), from Yahoo Finance.
    Spans over 6 months are returned as weekly closes. Also returns the total return over the period.
    """
    frame = yf.Ticker(ticker).history(start=start, end=end, interval="1d", auto_adjust=True)
    if frame.empty:
        return {"ticker": ticker, "error": "no price data"}
    closes = frame["Close"]
    closes.index = pd.DatetimeIndex(closes.index).tz_localize(None)
    if (closes.index[-1] - closes.index[0]).days > 183:
        closes = closes.resample("W-FRI").last().dropna()
    return {
        "ticker": ticker,
        "total_return": float(closes.iloc[-1] / closes.iloc[0] - 1),
        "closes": {d.date().isoformat(): round(float(c), 2) for d, c in closes.items()},
    }


# --- Bigdata.com: timestamped financial news and the earnings calendar ---

BIGDATA_URL = "https://api.bigdata.com"


def _bigdata(path: str, body: dict) -> dict:
    """POST with retries on rate limits and server errors (honours Retry-After). Out-of-credit 429s are not retried."""
    for attempt in range(4):
        response = httpx.post(
            f"{BIGDATA_URL}{path}", json=body, headers={"X-API-KEY": os.environ["JIMMY_BIGDATA_DEV"]}, timeout=60
        )
        if response.is_success:
            return response.json()
        out_of_credits = response.status_code == 429 and "credit" in response.text.lower()
        retryable = (response.status_code == 429 and not out_of_credits) or response.status_code >= 500
        if not retryable or attempt == 3:
            raise RuntimeError(f"Bigdata.com {path} failed: HTTP {response.status_code} {response.text[:200]}")
        try:
            delay = float(response.headers.get("retry-after", ""))
        except ValueError:
            delay = 2.0**attempt
        time.sleep(max(delay, 0.1) + random.random() * 0.25)
    raise AssertionError("unreachable")


def _bigdata_entity_id(ticker: str) -> str | None:
    results = _bigdata("/v1/knowledge-graph/companies", {"query": ticker, "types": ["PUBLIC"]}).get("results") or []
    match = next((c for c in results if (c.get("ticker") or "").upper() == ticker.upper()), None)
    return match["id"] if match else None


@tool
def search_news(query: str, start: str, end: str, ticker: str | None = None) -> list[dict] | str:
    """
    Search timestamped financial news between start and end (YYYY-MM-DD) with Bigdata.com. Pass `ticker` for a
    single company to restrict results to news about it. Returns up to 10 documents with headline, time, source, text.
    """
    try:
        filters: dict = {"timestamp": {"start": f"{start}T00:00:00Z", "end": f"{end}T23:59:59Z"}}
        entity_id = _bigdata_entity_id(ticker) if ticker else None
        if entity_id:
            filters["entity"] = {"search_in": "ALL", "all_of": [], "any_of": [entity_id], "none_of": []}
        results = _bigdata(
            "/v1/search", {"search_mode": "fast", "query": {"text": query, "filters": filters}, "max_chunks": 20}
        ).get("results") or []
    except Exception as e:  # noqa: BLE001 - tell the agent instead of failing the run
        return f"search_news failed: {e}"
    return [
        {
            "headline": d.get("headline"),
            "published": d.get("timestamp"),
            "source": (d.get("source") or {}).get("name"),
            "text": " ".join(" ".join(c["text"].split()) for c in (d.get("chunks") or [])[:3])[:1200],
        }
        for d in results[:10]
    ]


@tool
def get_earnings_dates(ticker: str, start: str, end: str) -> list[str] | str:
    """Earnings-call dates for a single company between start and end (YYYY-MM-DD), from Bigdata.com."""
    try:
        entity_id = _bigdata_entity_id(ticker)
        if entity_id is None:
            return []
        data = _bigdata(
            "/v1/events-calendar/query",
            {"rp_entity_id": [entity_id], "start_date": start, "end_date": end, "categories": ["earnings-call"], "limit": 100},
        )
    except Exception as e:  # noqa: BLE001 - tell the agent instead of failing the run
        return f"get_earnings_dates failed: {e}"
    return sorted(
        {e["event_datetime"][:10] for events in (data.get("results") or {}).values() for e in events if e.get("event_datetime")}
    )


# Anthropic's server-side web search: Claude runs the searches itself; results come back in the same response.
WEB_SEARCH = {"type": "web_search_20260209", "name": "web_search", "max_uses": 20}


MARKET_TOOLS = [get_ticker_info, get_price_history, search_news, get_earnings_dates, WEB_SEARCH]

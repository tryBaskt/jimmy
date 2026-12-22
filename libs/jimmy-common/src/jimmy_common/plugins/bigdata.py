"""Bigdata.com: news, filings, and earnings."""

import logging
from dataclasses import dataclass
from datetime import date

import httpx

from jimmy_common.plugins.errors import KeyRejected, OutOfCredit, ProviderUnavailable, RateLimited

log = logging.getLogger(__name__)

# Searches are charged by how much text comes back
MAX_CHUNKS = 10


@dataclass(frozen=True)
class Article:
    headline: str
    text: str  # the parts that match the search
    source: str
    date: str
    url: str | None


def key_check(api_key: str) -> tuple[str, dict[str, str]]:
    return "https://api.bigdata.com/v1/subscription/quotas", {"x-api-key": api_key}


def search(api_key: str, text: str, start: date, end: date) -> list[Article]:
    """What was published from `start` to `end`, both included. Raises any of the errors in errors.py."""
    body = {
        "search_mode": "fast",
        "query": {
            "text": text,
            "filters": {"timestamp": {"start": f"{start}T00:00:00Z", "end": f"{end}T23:59:59Z"}},
        },
        "max_chunks": MAX_CHUNKS,
    }
    try:
        response = httpx.post(
            "https://api.bigdata.com/v1/search", headers={"x-api-key": api_key}, json=body, timeout=30
        )
    except httpx.HTTPError as error:
        log.warning("Could not reach Bigdata.com: %s", type(error).__name__)
        raise ProviderUnavailable from error
    if response.status_code in (401, 403):
        raise KeyRejected
    if response.status_code == 429:  # for both
        raise OutOfCredit if "credits" in response.text else RateLimited
    if response.status_code != 200:
        log.warning("Bigdata.com answered %s", response.status_code)
        raise ProviderUnavailable
    try:
        return [_read(result) for result in response.json()["results"]]
    except (ValueError, KeyError, TypeError) as error:
        log.warning("Could not read what Bigdata.com sent: %s", type(error).__name__)
        raise ProviderUnavailable from error


def _read(result: dict) -> Article:
    url = result.get("url") or ""
    return Article(
        headline=result["headline"],
        text="\n".join(chunk["text"] for chunk in result["chunks"]),
        source=result["source"]["name"],
        date=result["timestamp"][:10],
        url=url if url.startswith(("https://", "http://")) else None,
    )

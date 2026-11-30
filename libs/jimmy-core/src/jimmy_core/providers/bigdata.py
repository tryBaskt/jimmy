"""
Bigdata.com (RavenPack) REST API: news, transcripts and filings search, company lookup, events calendar.
Docs: https://docs.bigdata.com/api-reference
"""

import hashlib
import json
import random
import time
from datetime import date, datetime
from typing import Any

import httpx

from ..cache import Cache, default_cache
from ..settings import get_secret, get_settings
from .base import CompanyMatch, NewsDoc

BASE_URL = "https://api.bigdata.com"
DAY = 24 * 3600


class BigdataError(RuntimeError):
    pass


class BigdataProvider:
    def __init__(self, cache: Cache | None = None):
        self.cache = cache or default_cache()

    def _post(self, path: str, body: dict) -> Any:
        """POST with retries on 429/5xx (honours Retry-After, else 1s, 2s, 4s). Out-of-credit 429s are not retried."""
        key = get_secret(get_settings().bigdata_secret_arn)
        for attempt in range(4):
            response = httpx.post(f"{BASE_URL}{path}", json=body, headers={"X-API-KEY": key}, timeout=60)
            if response.is_success:
                return response.json()
            out_of_credits = response.status_code == 429 and "credit" in response.text.lower()
            retryable = (response.status_code == 429 and not out_of_credits) or response.status_code >= 500
            if not retryable or attempt == 3:
                raise BigdataError(f"Bigdata.com {path} failed: HTTP {response.status_code} {response.text[:300]}")
            try:
                delay = float(response.headers.get("retry-after", ""))
            except ValueError:
                delay = 2.0**attempt
            time.sleep(max(delay, 0.1) + random.random() * 0.25)
        raise AssertionError("unreachable")

    def find_company(self, query: str) -> list[CompanyMatch]:
        key = f"bigdata:company:{query.lower()}"
        cached = self.cache.get(key)
        if cached is None:
            data = self._post("/v1/knowledge-graph/companies", {"query": query, "types": ["PUBLIC"]})
            cached = [
                {
                    "entity_id": c["id"],
                    "name": c.get("name") or "",
                    "ticker": c.get("ticker"),
                    "sector": c.get("sector"),
                    "industry": c.get("industry"),
                }
                for c in (data.get("results") or [])[:5]
            ]
            self.cache.set(key, cached, ttl_seconds=30 * DAY)
        return [CompanyMatch(**c) for c in cached]

    def search(
        self,
        text: str,
        start: datetime,
        end: datetime,
        entity_ids: list[str] | None = None,
        max_docs: int = 10,
    ) -> list[NewsDoc]:
        filters: dict = {
            "timestamp": {"start": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "end": end.strftime("%Y-%m-%dT%H:%M:%SZ")}
        }
        if entity_ids:
            filters["entity"] = {"search_in": "ALL", "all_of": [], "any_of": entity_ids, "none_of": []}
        body = {"search_mode": "fast", "query": {"text": text, "filters": filters}, "max_chunks": max_docs * 2}
        key = "bigdata:search:" + hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        cached = self.cache.get(key)
        if cached is None:
            cached = self._post("/v1/search", body).get("results") or []
            self.cache.set(key, cached, ttl_seconds=7 * DAY)
        docs = []
        for doc in cached[:max_docs]:
            stamp = doc.get("timestamp")
            docs.append(
                NewsDoc(
                    id=doc.get("id", ""),
                    headline=doc.get("headline") or "(no headline)",
                    timestamp=datetime.fromisoformat(stamp.replace("Z", "+00:00")) if stamp else None,
                    source=(doc.get("source") or {}).get("name"),
                    document_type=doc.get("document_type"),
                    url=doc.get("url"),
                    passages=[" ".join(c["text"].split())[:500] for c in (doc.get("chunks") or [])[:3]],
                )
            )
        return docs

    def earnings_dates(self, entity_id: str, start: date, end: date) -> list[date]:
        key = f"bigdata:earnings:{entity_id}:{start}:{end}"
        cached = self.cache.get(key)
        if cached is None:
            data = self._post(
                "/v1/events-calendar/query",
                {
                    "rp_entity_id": [entity_id],
                    "start_date": start.isoformat(),
                    "end_date": end.isoformat(),
                    "categories": ["earnings-call"],
                    "limit": 100,
                },
            )
            cached = sorted(
                {
                    e["event_datetime"][:10]
                    for events in (data.get("results") or {}).values()
                    for e in events
                    if e.get("event_datetime")
                }
            )
            self.cache.set(key, cached, ttl_seconds=7 * DAY)
        return [date.fromisoformat(d) for d in cached]

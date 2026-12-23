from datetime import date

import httpx
import pytest

from jimmy_common import plugins
from jimmy_common.plugins import finnhub

TOOLS = {tool.name: tool for tool in finnhub.TOOLS}


@pytest.fixture
def api(monkeypatch):
    """Stands in for Finnhub. `answers` is what each path sends, and `calls` is what it was sent."""

    class Api:
        status = 200

        def get(self, url, params, headers, timeout):
            assert headers == {"x-finnhub-token": "key"}
            path = url.removeprefix("https://finnhub.io/api/v1")
            self.calls.append((path, params))
            return httpx.Response(self.status, json=self.answers.get(path))

    fake = Api()
    fake.answers, fake.calls = {}, []
    monkeypatch.setattr(finnhub.httpx, "get", fake.get)
    return fake


def filing(day):
    return {"form": "8-K", "filedDate": f"{day} 00:00:00", "reportUrl": f"https://sec.test/{day}"}


def test_filings_are_the_newest_first(api):
    api.answers["/stock/filings"] = [filing(f"2026-01-{day:02}") for day in range(1, 31)]
    found = TOOLS["get_filings"].call("key", symbol="AAPL", form="8-K", start="2026-01-01", end=None)
    assert found[0] == {"form": "8-K", "filed": "2026-01-30", "url": "https://sec.test/2026-01-30"}
    assert len(found) == finnhub.MAX_FILINGS
    assert api.calls == [("/stock/filings", {"symbol": "AAPL", "form": "8-K", "from": "2026-01-01"})]


def test_financials_are_the_newest_periods(api):
    reports = [
        {"form": "10-K", "year": y, "endDate": f"{y}-09-28 00:00:00", "report": {"bs": y}} for y in (2023, 2025, 2024)
    ]
    api.answers["/stock/financials-reported"] = {"data": reports}
    found = TOOLS["get_financials"].call("key", symbol="AAPL", frequency="annual", start=None, end=None)
    assert [(r["year"], r["period_end"], r["report"]) for r in found] == [
        (2025, "2025-09-28", {"bs": 2025}),
        (2024, "2024-09-28", {"bs": 2024}),
    ]


def test_earnings_has_past_and_upcoming(api):
    api.answers = {
        "/stock/earnings": [{"actual": 1.88, "estimate": 1.97}],
        "/calendar/earnings": {"earningsCalendar": [{"date": "2027-01-28"}]},
    }
    found = TOOLS["get_earnings"].call("key", symbol="AAPL")
    assert found == {"past": [{"actual": 1.88, "estimate": 1.97}], "upcoming": [{"date": "2027-01-28"}]}
    assert api.calls[1][1]["from"] == str(date.today())


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, plugins.KeyRejected),
        (403, plugins.NotInPlan),
        (429, plugins.RateLimited),
        (500, plugins.ProviderUnavailable),
        (200, plugins.ProviderUnavailable),  # sends null instead of a list
    ],
)
def test_errors(api, status, error):
    api.status = status
    with pytest.raises(error):
        finnhub.get_filings("key", "AAPL")

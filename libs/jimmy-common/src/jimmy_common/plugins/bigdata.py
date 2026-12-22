"""Bigdata.com: news, filings, and earnings."""


def key_check(api_key: str) -> tuple[str, dict[str, str]]:
    return "https://api.bigdata.com/v1/subscription/quotas", {"x-api-key": api_key}

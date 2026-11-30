"""Provider response cache in the provider_cache table, so each Yahoo/Bigdata.com lookup is paid for once."""

import json
from typing import Any

from psycopg.types.json import Jsonb

from .db import connection


class Cache:
    def get(self, key: str) -> Any | None:
        with connection() as conn:
            row = conn.execute(
                "SELECT value FROM provider_cache WHERE key = %s AND (expires_at IS NULL OR expires_at > now())",
                (key,),
            ).fetchone()
        return row["value"] if row else None

    def set(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        with connection() as conn:
            conn.execute(
                """
                INSERT INTO provider_cache (key, value, expires_at)
                VALUES (%s, %s, CASE WHEN %s::int IS NULL THEN NULL ELSE now() + make_interval(secs => %s::int) END)
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, expires_at = EXCLUDED.expires_at
                """,
                (key, Jsonb(json.loads(json.dumps(value, default=str))), ttl_seconds, ttl_seconds),
            )


_default: Cache | None = None


def default_cache() -> Cache:
    global _default
    if _default is None:
        _default = Cache()
    return _default

"""
Read-only Gmail client (Gmail API v1 over HTTPS) for one user, from a stored OAuth refresh token.

Only the calls the research feed needs: list message ids, read metadata, read full messages and attachments.
"""

import base64
import html
import random
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from .settings import get_json_secret, get_settings

TOKEN_URL = "https://oauth2.googleapis.com/token"
# Gmail allows 250 quota units per user per second; a message read costs 5. Stay well under: 20 requests/second.
MAX_REQUESTS_PER_SECOND = 20
# Gmail reports per-user rate limits as 403 (not 429) with these reasons; they are safe to retry after a pause.
RATE_LIMIT_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded"}
API = "https://gmail.googleapis.com/gmail/v1/users/me"


class GmailAuthError(RuntimeError):
    """The refresh token was rejected (expired or revoked): the user must reconnect Gmail."""


def google_client() -> dict:
    """The OAuth client as {client_id, client_secret}."""
    return get_json_secret(get_settings().google_secret_arn)


@dataclass
class MessageMeta:
    id: str
    thread_id: str | None
    from_address: str
    subject: str
    received_at: datetime | None
    snippet: str
    list_id: str | None = None


@dataclass
class Attachment:
    filename: str
    mime_type: str
    attachment_id: str
    size: int


@dataclass
class FullMessage:
    meta: MessageMeta
    text: str
    attachments: list[Attachment] = field(default_factory=list)


def html_to_text(raw: str) -> str:
    text = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", raw)
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h[1-6]|tr)>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def _headers(payload: dict) -> dict[str, str]:
    return {h["name"].lower(): h["value"] for h in payload.get("headers", [])}


def _meta(message: dict) -> MessageMeta:
    headers = _headers(message.get("payload", {}))
    internal = message.get("internalDate")
    return MessageMeta(
        id=message["id"],
        thread_id=message.get("threadId"),
        from_address=headers.get("from", ""),
        subject=headers.get("subject", ""),
        received_at=datetime.fromtimestamp(int(internal) / 1000, tz=UTC) if internal else None,
        snippet=html.unescape(message.get("snippet", "")),
        list_id=headers.get("list-id"),
    )


class Gmail:
    def __init__(self, refresh_token: str):
        self._refresh_token = refresh_token
        self._access_token: str | None = None
        self._expires = 0.0
        self._http = httpx.Client(timeout=60)
        self._lock = threading.Lock()
        self._next_slot = 0.0

    def _throttle(self) -> None:
        """Spaces requests out (across threads) to stay under Gmail's per-user rate limit."""
        with self._lock:
            now = time.monotonic()
            wait = self._next_slot - now
            self._next_slot = max(now, self._next_slot) + 1 / MAX_REQUESTS_PER_SECOND
        if wait > 0:
            time.sleep(wait)

    @staticmethod
    def _rate_limited(response: httpx.Response) -> bool:
        if response.status_code == 429:
            return True
        if response.status_code != 403:
            return False
        try:
            errors = response.json().get("error", {}).get("errors", [])
        except ValueError:
            return False
        return any(e.get("reason") in RATE_LIMIT_REASONS for e in errors)

    def _token(self) -> str:
        if self._access_token and time.time() < self._expires - 60:
            return self._access_token
        client = google_client()
        response = self._http.post(
            TOKEN_URL,
            data={
                "client_id": client["client_id"],
                "client_secret": client["client_secret"],
                "refresh_token": self._refresh_token,
                "grant_type": "refresh_token",
            },
        )
        if response.status_code in (400, 401) and "invalid_grant" in response.text:
            raise GmailAuthError("Gmail access expired or was revoked. Reconnect Gmail.")
        response.raise_for_status()
        body = response.json()
        self._access_token = body["access_token"]
        self._expires = time.time() + int(body.get("expires_in", 3600))
        return self._access_token

    def _get(self, path: str, params: Any = None) -> dict:
        attempts = 8
        for attempt in range(attempts):
            self._throttle()
            response = self._http.get(
                f"{API}{path}", params=params, headers={"Authorization": f"Bearer {self._token()}"}
            )
            if response.status_code == 401 and attempt == 0:
                self._access_token = None  # token expired mid-run; refresh once
                continue
            retryable = self._rate_limited(response) or response.status_code in (500, 502, 503, 504)
            if retryable and attempt < attempts - 1:
                time.sleep(min(2**attempt, 64) + random.random())  # 1s, 2s, 4s ... up to about a minute
                continue
            response.raise_for_status()
            return response.json()
        raise RuntimeError(f"Gmail request failed: {path}")

    def email_address(self) -> str:
        return self._get("/profile")["emailAddress"]

    def list_ids(self, after: datetime) -> list[str]:
        """Message ids received after `after`, excluding chats, sent, drafts, spam and trash."""
        query = f"after:{int(after.timestamp())} -in:chats -in:sent -in:drafts -in:spam -in:trash"
        ids: list[str] = []
        token = None
        while True:
            params = {"q": query, "maxResults": 500, **({"pageToken": token} if token else {})}
            body = self._get("/messages", params)
            ids += [m["id"] for m in body.get("messages", [])]
            token = body.get("nextPageToken")
            if not token:
                return ids

    def metadata(self, message_id: str) -> MessageMeta:
        params = [("format", "metadata")] + [("metadataHeaders", h) for h in ("From", "Subject", "Date", "List-Id")]
        return _meta(self._get(f"/messages/{message_id}", params))

    def full(self, message_id: str) -> FullMessage:
        message = self._get(f"/messages/{message_id}", {"format": "full"})
        plain: list[str] = []
        rich: list[str] = []
        attachments: list[Attachment] = []

        def walk(part: dict) -> None:
            mime = part.get("mimeType", "")
            body = part.get("body", {})
            if part.get("filename") and body.get("attachmentId"):
                attachments.append(Attachment(part["filename"], mime, body["attachmentId"], int(body.get("size", 0))))
            elif mime == "text/plain" and body.get("data"):
                plain.append(_decode(body["data"]))
            elif mime == "text/html" and body.get("data"):
                rich.append(html_to_text(_decode(body["data"])))
            for child in part.get("parts", []) or []:
                walk(child)

        walk(message.get("payload", {}))
        text = "\n\n".join(plain) if plain else "\n\n".join(rich)
        return FullMessage(meta=_meta(message), text=text.strip(), attachments=attachments)

    def attachment(self, message_id: str, attachment_id: str) -> bytes:
        data = self._get(f"/messages/{message_id}/attachments/{attachment_id}")["data"]
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))

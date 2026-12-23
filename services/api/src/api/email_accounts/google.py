"""Google sign-in, and reading Gmail."""

import base64
import json
import os
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote, urlencode

import boto3
import httpx

SIGN_IN_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_URL = "https://gmail.googleapis.com/gmail/v1/users/me"
READ_EMAIL = "https://www.googleapis.com/auth/gmail.readonly"

TRIES = 6
RATE_LIMITS = {"rateLimitExceeded", "userRateLimitExceeded"}


class SignInRefused(Exception):
    """Google didn't give permission: the code is old, the user didn't allow it, or they took it back later."""


class GoogleUnavailable(Exception):
    """Google didn't give a usable answer."""


@dataclass(frozen=True)
class Message:
    received_at: datetime
    raw: bytes  # the whole email, with its attachments


def sign_in_url(state: str) -> str:
    query = {
        "client_id": _client()["client_id"],
        "redirect_uri": _redirect_uri(),
        "response_type": "code",
        "scope": READ_EMAIL,
        "state": state,
        # Together, these always give a refresh token, which keeps working while the user is away
        "access_type": "offline",
        "prompt": "consent select_account",
    }
    return f"{SIGN_IN_URL}?{urlencode(query)}"


def finish_sign_in(code: str) -> tuple[str, str]:
    """Swap the code Google sent back for the user's email address and refresh token."""
    tokens = _token(grant_type="authorization_code", code=code, redirect_uri=_redirect_uri())
    # Users can untick the permission and still continue
    if READ_EMAIL not in tokens.get("scope", "").split() or "refresh_token" not in tokens:
        raise SignInRefused
    profile = _get("/profile", tokens["access_token"])
    return profile["emailAddress"].lower(), tokens["refresh_token"]


class Mailbox:
    """One Gmail account, read-only."""

    def __init__(self, refresh_token: str):
        # Works for an hour, which is longer than a Lambda can run
        self._access_token = _token(grant_type="refresh_token", refresh_token=refresh_token)["access_token"]

    def list_messages(self, start: datetime, end: datetime) -> Iterator[str]:
        """The IDs of emails received around this time. Gmail searches by the second, so check each `received_at`."""
        query = f"after:{int(start.timestamp()) - 1} before:{int(end.timestamp()) + 1} -in:drafts -in:chats"
        page = {}
        while True:
            answer = _get("/messages", self._access_token, {"q": query, "maxResults": 500, **page})
            yield from (message["id"] for message in answer.get("messages", []))
            if "nextPageToken" not in answer:
                return
            page = {"pageToken": answer["nextPageToken"]}

    def read(self, message_id: str) -> Message | None:
        """None if it was deleted in the meantime."""
        answer = _get(f"/messages/{message_id}", self._access_token, {"format": "raw"}, missing_ok=True)
        if answer is None:
            return None
        raw = answer["raw"]
        return Message(
            received_at=datetime.fromtimestamp(int(answer["internalDate"]) / 1000, UTC),
            raw=base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)),
        )


def link_to_email(address: str, message_id: str) -> str:
    """Opens the email in Gmail, in the right account if the user is signed in to several."""
    return f"https://mail.google.com/mail/?{urlencode({'authuser': address})}#all/{quote(message_id, safe='')}"


def _client() -> dict:
    secret = boto3.client("secretsmanager").get_secret_value(SecretId=os.environ["GOOGLE_SECRET_ID"])
    return json.loads(secret["SecretString"])


def _redirect_uri() -> str:
    # Has to be listed in the Google Cloud console too, exactly the same
    return f"{os.environ['WEB_URL']}/plug-ins"


def _token(**fields: str) -> dict:
    try:
        response = httpx.post(TOKEN_URL, data={**_client(), **fields}, timeout=10)
    except httpx.HTTPError as error:
        raise GoogleUnavailable from error
    if response.status_code == 400 and "invalid_grant" in response.text:
        raise SignInRefused
    if response.status_code != 200:
        raise GoogleUnavailable(f"Google sign-in answered {response.status_code}")
    return response.json()


def _get(path: str, access_token: str, params: dict | None = None, missing_ok: bool = False) -> dict | None:
    headers = {"authorization": f"Bearer {access_token}"}
    for wait in [2**n for n in range(TRIES - 1)] + [None]:
        try:
            response = httpx.get(GMAIL_URL + path, params=params, headers=headers, timeout=30)
        except httpx.HTTPError as error:
            problem = type(error).__name__
        else:
            if response.status_code == 200:
                return response.json()
            if response.status_code == 404 and missing_ok:
                return None
            if response.status_code == 401 or (response.status_code == 403 and not _is_rate_limited(response)):
                raise SignInRefused
            problem = str(response.status_code)
        if wait:
            time.sleep(wait)
    raise GoogleUnavailable(f"Gmail didn't answer: {problem}")


def _is_rate_limited(response: httpx.Response) -> bool:
    try:
        return any(error.get("reason") in RATE_LIMITS for error in response.json()["error"]["errors"])
    except ValueError, KeyError, TypeError:
        return False

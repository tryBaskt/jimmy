"""Google sign-in, and reading Gmail."""

import base64
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from urllib.parse import urlencode

from api.email_accounts import shared
from api.email_accounts.shared import Message, SignInRefused

COMPANY = "Google"

SIGN_IN_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_URL = "https://gmail.googleapis.com/gmail/v1/users/me"
READ_EMAIL = "https://www.googleapis.com/auth/gmail.readonly"


def sign_in_url(state: str) -> str:
    query = {
        "client_id": _client()["client_id"],
        "redirect_uri": shared.redirect_uri(),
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
    tokens = _token(grant_type="authorization_code", code=code, redirect_uri=shared.redirect_uri())
    # Users can untick the permission and still continue
    if READ_EMAIL not in tokens.get("scope", "").split() or "refresh_token" not in tokens:
        raise SignInRefused
    profile = shared.get(f"{GMAIL_URL}/profile", tokens["access_token"]).json()
    return profile["emailAddress"].lower(), tokens["refresh_token"]


class Mailbox:
    """One Gmail account, read-only."""

    def __init__(self, refresh_token: str):
        self.credentials = refresh_token
        # Works for an hour, which is longer than a Lambda can run
        self._access_token = _token(grant_type="refresh_token", refresh_token=refresh_token)["access_token"]

    def list_messages(self, start: datetime, end: datetime) -> Iterator[str]:
        """The IDs of emails received around this time. Gmail searches by the second, so check each `received_at`."""
        query = f"after:{int(start.timestamp()) - 1} before:{int(end.timestamp()) + 1} -in:drafts -in:chats"
        page = {}
        while True:
            params = {"q": query, "maxResults": 500, **page}
            answer = shared.get(f"{GMAIL_URL}/messages", self._access_token, params).json()
            yield from (message["id"] for message in answer.get("messages", []))
            if "nextPageToken" not in answer:
                return
            page = {"pageToken": answer["nextPageToken"]}

    def read(self, message_id: str) -> Message | None:
        """None if it was deleted in the meantime."""
        url = f"{GMAIL_URL}/messages/{message_id}"
        response = shared.get(url, self._access_token, {"format": "raw"}, missing_ok=True)
        if response is None:
            return None
        answer = response.json()
        raw = answer["raw"]
        return Message(
            received_at=datetime.fromtimestamp(int(answer["internalDate"]) / 1000, UTC),
            raw=base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)),
        )


def _client() -> dict:
    return shared.read_client(os.environ["GOOGLE_SECRET_ID"])


def _token(**fields: str) -> dict:
    return shared.get_tokens(TOKEN_URL, {**_client(), **fields})

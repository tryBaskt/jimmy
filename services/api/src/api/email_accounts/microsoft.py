"""Microsoft sign-in, and reading Outlook through Microsoft Graph. Works for personal, work, and school accounts."""

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from threading import Semaphore
from urllib.parse import quote, urlencode

import httpx

from api.email_accounts import shared
from api.email_accounts.shared import Message, SignInRefused

COMPANY = "Microsoft"

SIGN_IN_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
TOKEN_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
GRAPH_URL = "https://graph.microsoft.com/v1.0/me"
# User.Read gives the account's email address, and offline_access a refresh token
SCOPE = "offline_access User.Read Mail.Read"

# Without this, an email's ID changes when it's moved to another folder, and its papers would be found again
PERMANENT_IDS = {"prefer": 'IdType="ImmutableId"'}
AT_ONCE = 4  # the most requests Graph takes at once for one mailbox


def sign_in_url(state: str) -> str:
    query = {
        "client_id": _client()["client_id"],
        "redirect_uri": shared.redirect_uri(),
        "response_type": "code",
        "scope": SCOPE,
        "state": state,
        "prompt": "select_account",
    }
    return f"{SIGN_IN_URL}?{urlencode(query)}"


def finish_sign_in(code: str) -> tuple[str, str]:
    """Swap the code Microsoft sent back for the user's email address and refresh token."""
    tokens = _token(grant_type="authorization_code", code=code, redirect_uri=shared.redirect_uri())
    # They can come back with https://graph.microsoft.com/ in front
    scopes = {scope.rsplit("/", 1)[-1].lower() for scope in tokens.get("scope", "").split()}
    if "mail.read" not in scopes or "refresh_token" not in tokens:
        raise SignInRefused
    params = {"$select": "mail,userPrincipalName"}
    profile = shared.get(GRAPH_URL, tokens["access_token"], params).json()
    return (profile.get("mail") or profile["userPrincipalName"]).lower(), tokens["refresh_token"]


class Mailbox:
    """One Outlook account, read-only."""

    def __init__(self, refresh_token: str):
        # Works for about an hour, which is longer than a Lambda can run
        tokens = _token(grant_type="refresh_token", refresh_token=refresh_token)
        self._access_token = tokens["access_token"]
        # Each one expires, so Microsoft sends a new one to use from now on
        self.credentials = tokens.get("refresh_token", refresh_token)
        self._received_at: dict[str, datetime] = {}
        self._turns = Semaphore(AT_ONCE)

    def list_messages(self, start: datetime, end: datetime) -> Iterator[str]:
        """The IDs of emails received around this time. It's to the second, so check each `received_at`."""
        # Like Gmail's search, leave out what's in these folders
        folders = [self._get(f"/mailFolders/{name}", {"$select": "id"}) for name in ("deleteditems", "junkemail")]
        skipped = {folder.json()["id"] for folder in folders}
        url = f"{GRAPH_URL}/messages"
        first, last = _to_second(start), _to_second(end + timedelta(seconds=1))
        params = {
            "$filter": f"receivedDateTime ge {first} and receivedDateTime lt {last}",
            "$select": "id,receivedDateTime,isDraft,parentFolderId",
            "$top": 1000,
        }
        while url:
            answer = shared.get(url, self._access_token, params, PERMANENT_IDS).json()
            for message in answer["value"]:
                if not message["isDraft"] and message["parentFolderId"] not in skipped:
                    self._received_at[message["id"]] = datetime.fromisoformat(message["receivedDateTime"])
                    yield message["id"]
            url, params = answer.get("@odata.nextLink"), None  # the link has them already

    def read(self, message_id: str) -> Message | None:
        """An email from `list_messages`. None if it was deleted in the meantime."""
        with self._turns:
            response = self._get(f"/messages/{quote(message_id, safe='')}/$value", missing_ok=True)
        if response is None:
            return None
        return Message(received_at=self._received_at[message_id], raw=response.content)

    def _get(self, path: str, params: dict | None = None, missing_ok: bool = False) -> httpx.Response | None:
        return shared.get(GRAPH_URL + path, self._access_token, params, PERMANENT_IDS, missing_ok)


def _to_second(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _client() -> dict:
    return shared.read_client(os.environ["MICROSOFT_SECRET_ID"])


def _token(**fields: str) -> dict:
    return shared.get_tokens(TOKEN_URL, {**_client(), "scope": SCOPE, **fields})

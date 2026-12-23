"""What signing in and reading email have in common for every provider."""

import json
import os
import time
from dataclasses import dataclass
from datetime import datetime

import boto3
import httpx

TRIES = 6
MAX_WAIT_SECONDS = 60
# The user has to sign in again
REFUSALS = {"invalid_grant", "interaction_required", "consent_required"}
RATE_LIMITS = {"rateLimitExceeded", "userRateLimitExceeded"}


class SignInRefused(Exception):
    """The provider didn't give permission: the code is old, the user didn't allow it, or they took it back later."""


class EmailUnavailable(Exception):
    """The provider didn't give a usable answer."""


@dataclass(frozen=True)
class Message:
    received_at: datetime
    raw: bytes  # the whole email, with its attachments


def read_client(secret_id: str) -> dict:
    """Jimmy's client_id and client_secret with the provider."""
    secret = boto3.client("secretsmanager").get_secret_value(SecretId=secret_id)
    return json.loads(secret["SecretString"])


def redirect_uri() -> str:
    # Has to be listed with the provider too, exactly the same
    return f"{os.environ['WEB_URL']}/plug-ins"


def get_tokens(url: str, fields: dict) -> dict:
    try:
        response = httpx.post(url, data=fields, timeout=10)
    except httpx.HTTPError as error:
        raise EmailUnavailable from error
    if response.status_code == 200:
        return response.json()
    problem = _error(response)
    if problem in REFUSALS:
        raise SignInRefused
    raise EmailUnavailable(f"The sign-in answered {response.status_code}: {problem}")


def get(
    url: str, access_token: str, params: dict | None = None, headers: dict | None = None, missing_ok: bool = False
) -> httpx.Response | None:
    headers = {"authorization": f"Bearer {access_token}", **(headers or {})}
    for wait in [2**n for n in range(TRIES - 1)] + [None]:
        try:
            response = httpx.get(url, params=params, headers=headers, timeout=30)
        except httpx.HTTPError as error:
            problem = type(error).__name__
        else:
            if response.status_code == 200:
                return response
            if response.status_code == 404 and missing_ok:
                return None
            if response.status_code == 401 or (response.status_code == 403 and not _is_rate_limited(response)):
                raise SignInRefused
            problem = str(response.status_code)
            asked_to_wait = response.headers.get("retry-after", "")
            if wait and asked_to_wait.isdigit():
                wait = min(max(wait, int(asked_to_wait)), MAX_WAIT_SECONDS)
        if wait:
            time.sleep(wait)
    raise EmailUnavailable(f"The mailbox didn't answer: {problem}")


def _error(response: httpx.Response) -> str | None:
    try:
        return response.json()["error"]
    except ValueError, KeyError, TypeError:
        return None


def _is_rate_limited(response: httpx.Response) -> bool:
    try:
        return any(error.get("reason") in RATE_LIMITS for error in response.json()["error"]["errors"])
    except ValueError, KeyError, TypeError:
        return False

"""The email accounts users connect, for Jimmy to find research papers in."""

import base64
import json
import os
import time
from datetime import datetime
from typing import Literal
from uuid import UUID

from botocore.exceptions import ClientError
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api import sqs
from api.email_accounts import PROVIDERS, schedules
from api.email_accounts.shared import EmailUnavailable, SignInRefused
from api.email_scans import scans
from jimmy_common import db, keys
from jimmy_common.service import UserId

router = APIRouter(prefix="/email-accounts")

SIGN_IN_SECONDS = 15 * 60

Provider = Literal["GMAIL", "OUTLOOK"]


class Account(BaseModel):
    id: UUID
    provider: Provider
    email: str
    status: Literal["ACTIVE", "NEEDS_SIGN_IN"]
    scan_frequency: schedules.Frequency
    last_scanned_at: datetime | None
    # The latest scan's
    scan_status: Literal["RUNNING", "DONE", "FAILED"] | None


class SignIn(BaseModel):
    provider: Provider


class SignInLink(BaseModel):
    url: str


class FinishedSignIn(BaseModel):
    """What the provider sent back."""

    code: str
    state: str


class ScanFrequency(BaseModel):
    provider: Provider
    scan_frequency: schedules.Frequency


@router.get("")
def list_accounts(user_id: UserId) -> list[Account]:
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT a.id, a.provider, a.email, a.status, a.scan_frequency,
                   (SELECT max(finished_at) FROM email_scans WHERE email_account_id = a.id AND status = 'DONE')
                       AS last_scanned_at,
                   (SELECT status FROM email_scans WHERE email_account_id = a.id ORDER BY started_at DESC LIMIT 1)
                       AS scan_status
            FROM email_accounts a
            WHERE a.user_id = %s AND a.status <> 'INACTIVE'
            ORDER BY a.created_at, a.email
            """,
            (user_id,),
        ).fetchall()


@router.post("/sign-in-link")
def create_sign_in_link(body: SignIn, user_id: UserId) -> SignInLink:
    """Where to send the user to connect an account, or to sign in to one again."""
    return SignInLink(url=PROVIDERS[body.provider].sign_in_url(_make_state(user_id, body.provider)))


@router.post("", status_code=204)
def connect_account(body: FinishedSignIn, user_id: UserId) -> None:
    provider = _read_state(user_id, body.state)
    company = PROVIDERS[provider].COMPANY
    try:
        email, credentials = PROVIDERS[provider].finish_sign_in(body.code)
    except SignInRefused:
        raise HTTPException(400, f"{company} didn't give permission to read this account's email")
    except EmailUnavailable:
        raise HTTPException(502, f"Couldn't reach {company}")
    encrypted = keys.encrypt(credentials, user_id, provider)
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO email_accounts (user_id, provider, email, encrypted_credentials, status, scan_frequency)
            VALUES (%(user_id)s, %(provider)s, %(email)s, %(encrypted)s, 'ACTIVE', coalesce(
                (SELECT scan_frequency FROM email_accounts
                 WHERE user_id = %(user_id)s AND provider = %(provider)s AND status <> 'INACTIVE' LIMIT 1),
                'DAILY'))
            ON CONFLICT (user_id, provider, email) DO UPDATE
            SET encrypted_credentials = excluded.encrypted_credentials, status = 'ACTIVE',
                scan_frequency = excluded.scan_frequency, updated_at = now()
            """,
            {"user_id": user_id, "provider": provider, "email": email, "encrypted": encrypted},
        )
    schedules.update(user_id)


@router.delete("/{account_id}", status_code=204)
def remove_account(account_id: UUID, user_id: UserId) -> None:
    """Mark the account INACTIVE and erase the permission to read it. Papers already saved from it stay."""
    with db.connect() as conn:
        conn.execute(
            "UPDATE email_accounts SET status = 'INACTIVE', encrypted_credentials = NULL, updated_at = now()"
            " WHERE id = %s AND user_id = %s",
            (account_id, user_id),
        )
    schedules.update(user_id)


@router.put("/scan-frequency", status_code=204)
def set_scan_frequency(body: ScanFrequency, user_id: UserId) -> None:
    """For all of the user's accounts with this provider."""
    with db.connect() as conn:
        conn.execute(
            "UPDATE email_accounts SET scan_frequency = %s, updated_at = now() WHERE user_id = %s AND provider = %s",
            (body.scan_frequency, user_id, body.provider),
        )
    schedules.update(user_id)


@router.post("/scan", status_code=204)
def scan_now(user_id: UserId) -> None:
    """Scan all of the user's accounts without waiting for their schedules. One that's being scanned already is left alone."""
    with db.connect() as conn:
        accounts = conn.execute(
            "SELECT id, provider, status, scan_since FROM email_accounts WHERE user_id = %s AND status <> 'INACTIVE'",
            (user_id,),
        ).fetchall()
        if not any(account["scan_since"] for account in accounts):
            raise HTTPException(409, "Connect Gmail or Outlook, and add an Anthropic or OpenAI key, in Plug-ins first.")
        active = [account["id"] for account in accounts if account["status"] == "ACTIVE"]
        if not active:
            companies = " and ".join(sorted({PROVIDERS[account["provider"]].COMPANY for account in accounts}))
            raise HTTPException(409, f"Your {companies} sign-in expired. Sign in again in Plug-ins.")
        started = [id for id in active if scans.start(conn, id)]
        # Inside the transaction, so no scan is left waiting if the queue is down
        sqs.send(os.environ["EMAIL_SCANS_QUEUE_URL"], [({"email_account_id": str(id)}, user_id) for id in started])


# The provider sends the state back with the code. It's encrypted for one user, so a code from someone else's sign-in
# can't be added to their account.


def _make_state(user_id: str, provider: str) -> str:
    state = json.dumps({"provider": provider, "expires_at": time.time() + SIGN_IN_SECONDS})
    return base64.urlsafe_b64encode(keys.encrypt(state, user_id, "sign-in")).decode()


def _read_state(user_id: str, state: str) -> str:
    try:
        content = json.loads(keys.decrypt(base64.urlsafe_b64decode(state), user_id, "sign-in"))
    except ClientError as error:
        if error.response["Error"]["Code"] != "InvalidCiphertextException":
            raise
        raise HTTPException(400, "This sign-in wasn't started by this user")
    except ValueError:
        raise HTTPException(400, "This sign-in wasn't started by this user")
    if time.time() > content["expires_at"]:
        raise HTTPException(400, "This sign-in took too long")
    return content["provider"]

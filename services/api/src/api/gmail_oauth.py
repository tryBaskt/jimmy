"""
Connecting Gmail with Google OAuth (read-only scope).

GET /gmail/connect   (signed in) returns the Google consent URL with a one-time `state`.
GET /gmail/callback  (called by Google) checks `state`, exchanges the code, stores the KMS-encrypted refresh token,
                     and sends the browser back to the web app's Feed page.
"""

import base64
import json
import os
import secrets
import urllib.error
import urllib.parse
import urllib.request

import boto3

from . import db

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
SCOPE = "https://www.googleapis.com/auth/gmail.readonly"

_kms = boto3.client("kms")
_secrets = boto3.client("secretsmanager")
_client: dict | None = None


def _google_client() -> dict:
    global _client
    if _client is None:
        _client = json.loads(_secrets.get_secret_value(SecretId=os.environ["GOOGLE_SECRET_ARN"])["SecretString"])
    return _client


def _redirect_uri() -> str:
    return os.environ["API_URL"].rstrip("/") + "/gmail/callback"


def _redirect(path: str) -> dict:
    return {"statusCode": 302, "headers": {"location": os.environ["WEB_URL"].rstrip("/") + path}, "body": ""}


def connect(user_id: str) -> dict:
    state = secrets.token_urlsafe(32)
    db.execute("DELETE FROM oauth_states WHERE expires_at < now()")
    db.execute(
        "INSERT INTO oauth_states (state, user_id, expires_at) "
        "VALUES (:state, :user_id, now() + interval '10 minutes')",
        {"state": state, "user_id": user_id},
    )
    params = {
        "client_id": _google_client()["client_id"],
        "redirect_uri": _redirect_uri(),
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",  # we need a refresh token
        "prompt": "consent",  # always returns a refresh token, also on reconnect
        "state": state,
    }
    return {"url": f"{AUTH_URL}?{urllib.parse.urlencode(params)}"}


def _post_form(url: str, data: dict) -> dict:
    request = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), method="POST")
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read())


def _get_json(url: str, token: str) -> dict:
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read())


def callback(query: dict) -> dict:
    if query.get("error") or not query.get("code") or not query.get("state"):
        return _redirect("/feed?gmail=denied")
    rows = db.execute(
        "DELETE FROM oauth_states WHERE state = :state AND expires_at > now() RETURNING user_id",
        {"state": query["state"]},
    )
    if not rows:
        return _redirect("/feed?gmail=expired")
    user_id = rows[0]["user_id"]
    client = _google_client()
    try:
        tokens = _post_form(
            TOKEN_URL,
            {
                "code": query["code"],
                "client_id": client["client_id"],
                "client_secret": client["client_secret"],
                "redirect_uri": _redirect_uri(),
                "grant_type": "authorization_code",
            },
        )
    except urllib.error.HTTPError:
        return _redirect("/feed?gmail=failed")
    if SCOPE not in tokens.get("scope", "").split() or not tokens.get("refresh_token"):
        return _redirect("/feed?gmail=missing_permission")
    email = _get_json(PROFILE_URL, tokens["access_token"]).get("emailAddress")
    cipher = base64.b64encode(
        _kms.encrypt(
            KeyId=os.environ["TOKEN_KMS_KEY_ARN"],
            Plaintext=tokens["refresh_token"].encode(),
            EncryptionContext={"user_id": user_id},
        )["CiphertextBlob"]
    ).decode()
    db.execute(
        """
        INSERT INTO mail_connections (user_id, provider, email_address, refresh_token_cipher, status)
        VALUES (:user_id, 'gmail', :email, :cipher, 'connected')
        ON CONFLICT (user_id) DO UPDATE SET email_address = EXCLUDED.email_address,
          refresh_token_cipher = EXCLUDED.refresh_token_cipher, status = 'connected', updated_at = now()
        """,
        {"user_id": user_id, "email": email, "cipher": cipher},
    )
    return _redirect("/feed?connected=1")

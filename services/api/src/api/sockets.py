"""The WebSocket connections that tell a user's open pages when something is new.

API Gateway holds the connections. The gateway Lambda tells the service when one opens or closes, and the service sends
messages through API Gateway. Pages only listen, and send everything else as ordinary requests.
"""

import hashlib
import json
import logging
import secrets
from functools import cache

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from jimmy_common import db
from jimmy_common.service import UserId

log = logging.getLogger(__name__)

# Only the gateway Lambda can reach these two: they aren't in its ROUTES, so a request from a browser gets a 404
gateway_router = APIRouter(prefix="/sockets")
router = APIRouter(prefix="/notes")


class Pass(BaseModel):
    socket_pass: str


class NewSocket(BaseModel):
    connection_id: str
    socket_pass: str
    endpoint: str


class ClosedSocket(BaseModel):
    connection_id: str


@router.post("/socket-pass", status_code=201)
def create_pass(user_id: UserId) -> Pass:
    """Opens one connection, within a minute."""
    socket_pass = secrets.token_urlsafe(32)
    with db.connect() as conn:
        conn.execute("DELETE FROM socket_passes WHERE expires_at < now()")
        conn.execute(
            "INSERT INTO socket_passes (pass_hash, user_id, expires_at) VALUES (%s, %s, now() + interval '1 minute')",
            (_hash(socket_pass), user_id),
        )
    return Pass(socket_pass=socket_pass)


@gateway_router.post("", status_code=204)
def open_socket(body: NewSocket) -> None:
    with db.connect() as conn:
        used = conn.execute(
            "DELETE FROM socket_passes WHERE pass_hash = %s AND expires_at > now() RETURNING user_id",
            (_hash(body.socket_pass),),
        ).fetchone()
        if not used:
            raise HTTPException(403, "The pass is too old, or was already used")
        # API Gateway closes every connection after 2 hours
        conn.execute("DELETE FROM sockets WHERE created_at < now() - interval '3 hours'")
        conn.execute(
            "INSERT INTO sockets (connection_id, user_id, endpoint) VALUES (%s, %s, %s)",
            (body.connection_id, used["user_id"], body.endpoint),
        )


@gateway_router.post("/closed", status_code=204)
def close_socket(body: ClosedSocket) -> None:
    _forget(body.connection_id)


def send(user_id: str, message: dict) -> None:
    """Send to all of the user's open pages. One that misses it catches up when it connects again."""
    send_to(find_open(user_id), message)


def find_open(user_id: str) -> list[dict]:
    """The connections of the user's open pages."""
    with db.connect() as conn:
        return conn.execute("SELECT connection_id, endpoint FROM sockets WHERE user_id = %s", (user_id,)).fetchall()


def send_to(pages: list[dict], message: dict) -> None:
    for row in pages:
        try:
            _post(row["endpoint"], row["connection_id"], json.dumps(message).encode())
        except ClientError as error:
            if error.response["Error"]["Code"] == "GoneException":
                _forget(row["connection_id"])
            else:
                log.warning("Couldn't send to a page: %s", error.response["Error"]["Code"])
        except BotoCoreError as error:
            log.warning("Couldn't send to a page: %s", type(error).__name__)


def _post(endpoint: str, connection_id: str, data: bytes) -> None:
    _client(endpoint).post_to_connection(ConnectionId=connection_id, Data=data)


@cache
def _client(endpoint: str):
    """Kept, because an answer is sent many times while it's being written."""
    config = Config(connect_timeout=3, read_timeout=5)
    return boto3.client("apigatewaymanagementapi", endpoint_url=endpoint, config=config)


def _forget(connection_id: str) -> None:
    with db.connect() as conn:
        conn.execute("DELETE FROM sockets WHERE connection_id = %s", (connection_id,))


def _hash(socket_pass: str) -> str:
    return hashlib.sha256(socket_pass.encode()).hexdigest()

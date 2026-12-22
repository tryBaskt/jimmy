"""The plug-ins users can connect, and the API keys they connect them with."""

from concurrent.futures import ThreadPoolExecutor
from typing import Annotated

from botocore.exceptions import ClientError
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints

from jimmy_common import db, keys, plugins
from jimmy_common.service import UserId

router = APIRouter(prefix="/plugins")


class Plugin(BaseModel):
    id: str
    name: str
    description: str
    logo_file: str
    background_color: str
    key_url: str
    key_last4: str | None  # None when the user hasn't connected it


class NewKey(BaseModel):
    api_key: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=20, max_length=1000, pattern=r"^[!-~]+$")
    ]


@router.get("")
def list_plugins(user_id: UserId) -> list[Plugin]:
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT p.id, p.name, p.description, p.logo_file, p.background_color, p.key_url, u.key_last4
            FROM plugins p
            LEFT JOIN user_plugins u ON u.plugin_id = p.id AND u.user_id = %s AND u.status = 'ACTIVE'
            WHERE p.enabled
            ORDER BY p.created_at, p.name
            """,
            (user_id,),
        ).fetchall()


class LlmModel(BaseModel):
    id: str
    name: str
    provider: str


class LlmAccess(BaseModel):
    models: list[LlmModel]
    rejected: list[str]  # providers that no longer accept the user's key
    unavailable: list[str]  # providers that couldn't be asked just now


@router.get("/models")
def list_models(user_id: UserId) -> LlmAccess:
    """The LLMs the user's saved keys can use right now, asked from each provider."""
    with db.connect() as conn:
        connected = conn.execute(
            """
            SELECT p.id, p.name, u.encrypted_key
            FROM plugins p
            JOIN user_plugins u ON u.plugin_id = p.id AND u.user_id = %s AND u.status = 'ACTIVE'
            WHERE p.enabled AND p.id = ANY(%s)
            ORDER BY p.created_at, p.name
            """,
            (user_id, plugins.LLM_PLUGINS),
        ).fetchall()

    def ask(plugin: dict) -> list[plugins.Model] | Exception:
        try:
            return plugins.list_models(plugin["id"], keys.decrypt(plugin["encrypted_key"], user_id, plugin["id"]))
        except (plugins.KeyRejected, plugins.ProviderUnavailable) as error:
            return error
        except ClientError as error:
            # A key that can't be decrypted has to be added again, like one the provider turned down
            if error.response["Error"]["Code"] == "InvalidCiphertextException":
                return plugins.KeyRejected()
            raise

    access = LlmAccess(models=[], rejected=[], unavailable=[])
    with ThreadPoolExecutor() as pool:
        for plugin, answer in zip(connected, pool.map(ask, connected)):
            if isinstance(answer, plugins.KeyRejected):
                access.rejected.append(plugin["name"])
            elif isinstance(answer, plugins.ProviderUnavailable):
                access.unavailable.append(plugin["name"])
            else:
                access.models += [LlmModel(id=m.id, name=m.name, provider=plugin["name"]) for m in answer]
    return access


@router.put("/{plugin_id}/key", status_code=204)
def save_key(plugin_id: str, body: NewKey, user_id: UserId) -> None:
    """Test the user's key, then add or replace it. Also reconnects a plug-in they removed earlier."""
    with db.connect() as conn:
        if not conn.execute("SELECT 1 FROM plugins WHERE id = %s AND enabled", (plugin_id,)).fetchone():
            raise HTTPException(404, "No such plug-in")
    try:
        plugins.check_key(plugin_id, body.api_key)
    except plugins.KeyRejected:
        raise HTTPException(400, "The provider didn't accept this key")
    except plugins.ProviderUnavailable:
        raise HTTPException(502, "Couldn't test the key with the provider")
    encrypted_key = keys.encrypt(body.api_key, user_id, plugin_id)
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO user_plugins (user_id, plugin_id, encrypted_key, key_last4, status)
            VALUES (%s, %s, %s, %s, 'ACTIVE')
            ON CONFLICT (user_id, plugin_id) DO UPDATE
            SET encrypted_key = excluded.encrypted_key, key_last4 = excluded.key_last4,
                status = 'ACTIVE', updated_at = now()
            """,
            (user_id, plugin_id, encrypted_key, body.api_key[-4:]),
        )


@router.delete("/{plugin_id}/key", status_code=204)
def remove_key(plugin_id: str, user_id: UserId) -> None:
    """Mark the user's plug-in INACTIVE and erase the saved key."""
    with db.connect() as conn:
        conn.execute(
            """
            UPDATE user_plugins
            SET status = 'INACTIVE', encrypted_key = NULL, key_last4 = NULL, updated_at = now()
            WHERE user_id = %s AND plugin_id = %s AND status = 'ACTIVE'
            """,
            (user_id, plugin_id),
        )

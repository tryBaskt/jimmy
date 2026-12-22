"""What the user's saved keys let Jimmy do with each LLM provider."""

from concurrent.futures import ThreadPoolExecutor

from botocore.exceptions import ClientError
from pydantic import BaseModel

from jimmy_common import db, keys, plugins


class LlmModel(BaseModel):
    id: str
    name: str
    provider: str


class LlmAccess(BaseModel):
    models: list[LlmModel]
    rejected: list[str]  # providers that no longer accept the user's key
    unavailable: list[str]  # providers that couldn't be asked just now


class NoKey(Exception):
    """The user has no key saved for this provider."""


def list_models(user_id: str) -> LlmAccess:
    """The LLMs the user's keys can use right now, asked from each provider."""

    def ask(plugin: dict) -> list[plugins.Model] | Exception:
        try:
            return plugins.list_models(plugin["id"], _decrypt(plugin, user_id))
        except (plugins.KeyRejected, plugins.ProviderUnavailable) as error:
            return error

    connected = _connected(user_id, plugins.LLM_PLUGINS)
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


def key_for(user_id: str, plugin_id: str) -> str:
    connected = _connected(user_id, [plugin_id])
    if not connected:
        raise NoKey
    return _decrypt(connected[0], user_id)


def _connected(user_id: str, plugin_ids: list[str]) -> list[dict]:
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT p.id, p.name, u.encrypted_key
            FROM plugins p
            JOIN user_plugins u ON u.plugin_id = p.id AND u.user_id = %s AND u.status = 'ACTIVE'
            WHERE p.enabled AND p.id = ANY(%s)
            ORDER BY p.created_at, p.name
            """,
            (user_id, plugin_ids),
        ).fetchall()


def _decrypt(plugin: dict, user_id: str) -> str:
    try:
        return keys.decrypt(plugin["encrypted_key"], user_id, plugin["id"])
    except ClientError as error:
        # A key that can't be decrypted has to be added again, like one the provider turned down
        if error.response["Error"]["Code"] == "InvalidCiphertextException":
            raise plugins.KeyRejected from error
        raise

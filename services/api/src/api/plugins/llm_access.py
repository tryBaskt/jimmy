"""What the user's saved keys let Jimmy do with each LLM provider."""

from concurrent.futures import ThreadPoolExecutor

from botocore.exceptions import ClientError
from pydantic import BaseModel, Field

from api import exchanges
from api.prompts.store import PromptUnavailable
from api.workflow_models import Workflow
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


# What users see when a model can't be asked. Most are the errors in jimmy_common/plugins/errors.py.
ERRORS = {
    plugins.KeyRejected: "The provider rejected your saved key.",
    plugins.OutOfCredit: "Your account with the provider is out of credit.",
    plugins.RateLimited: "Your account with the provider reached its rate limit.",
    plugins.ModelUnavailable: "Your key can't use the model this needs.",
    plugins.ProviderUnavailable: "The provider didn't give an answer.",
    PromptUnavailable: "Something went wrong.",
}
# The ones that can pass by waiting
TEMPORARY = (plugins.RateLimited, plugins.ProviderUnavailable, PromptUnavailable)


class ResearchModel(BaseModel):
    user_id: str
    plugin_id: str
    api_key: str = Field(repr=False)
    model: str

    def ask(self, instructions: str, text: str, answer_format: dict, exchange: exchanges.Exchange, **options) -> str:
        """Like `plugins.ask`, and saves the exchange."""
        answer = None
        try:
            answer = plugins.ask(self.plugin_id, self.api_key, self.model, instructions, text, answer_format, **options)
        finally:
            exchanges.save(self.user_id, exchange, self.model, instructions, text, answer)
        return answer


def model_for(user_id: str, workflow: Workflow) -> ResearchModel | None:
    """The workflow's model, on the user's key. None if they have no key for any of its providers."""
    if not (plugin := _find_model(user_id, workflow)):
        return None
    return ResearchModel(
        user_id=user_id, plugin_id=plugin["id"], api_key=_decrypt(plugin, user_id), model=plugin["model"]
    )


def model_name_for(user_id: str, workflow: Workflow) -> str | None:
    plugin = _find_model(user_id, workflow)
    return plugin["model"] if plugin else None


def _find_model(user_id: str, workflow: Workflow) -> dict | None:
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT p.id, m.model, u.encrypted_key
            FROM workflow_models m
            JOIN plugins p ON p.id = m.provider AND p.enabled
            JOIN user_plugins u ON u.plugin_id = p.id AND u.user_id = %s AND u.status = 'ACTIVE'
            WHERE m.workflow = %s ORDER BY m.priority LIMIT 1
            """,
            (user_id, workflow),
        ).fetchone()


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


def connected_plugins(user_id: str) -> dict[str, bool]:
    """Every plug-in's name, and whether the user has a key for it."""
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT p.name, u.user_id IS NOT NULL AS connected FROM plugins p
            LEFT JOIN user_plugins u ON u.plugin_id = p.id AND u.user_id = %s AND u.status = 'ACTIVE'
            WHERE p.enabled ORDER BY p.created_at, p.name
            """,
            (user_id,),
        ).fetchall()
    return {row["name"]: row["connected"] for row in rows}


def tool_keys(user_id: str) -> dict[str, str]:
    """The user's key for each plug-in that has lookups, by its ID. One that has to be added again is left out."""
    found = {}
    for plugin in _connected(user_id, [id for id, plugin in plugins.PLUGINS.items() if hasattr(plugin, "TOOLS")]):
        try:
            found[plugin["id"]] = _decrypt(plugin, user_id)
        except plugins.KeyRejected:
            pass
    return found


def _connected(user_id: str, plugin_ids: list[str]) -> list[dict]:
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT p.id, p.name, u.encrypted_key
            FROM plugins p
            JOIN user_plugins u ON u.plugin_id = p.id AND u.user_id = %s AND u.status = 'ACTIVE'
            WHERE p.enabled AND p.id = ANY(%s::text[])
            ORDER BY p.created_at, p.name
            """,
            (user_id, f"{{{','.join(plugin_ids)}}}"),
        ).fetchall()


def _decrypt(plugin: dict, user_id: str) -> str:
    try:
        return keys.decrypt(plugin["encrypted_key"], user_id, plugin["id"])
    except ClientError as error:
        # A key that can't be decrypted has to be added again, like one the provider turned down
        if error.response["Error"]["Code"] == "InvalidCiphertextException":
            raise plugins.KeyRejected from error
        raise

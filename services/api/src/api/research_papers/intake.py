"""What every paper goes through before it's saved, whether the user uploaded it or it came from their email."""

import hashlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, nullcontext
from uuid import UUID

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from api import pdf
from api.plugins import llm_access
from api.portfolio_checks import checks as portfolio_checks
from api.prompts import store
from api.research_papers import duplicates, paper_check, storage
from api.search import items
from api.watchlist_checks import checks
from jimmy_common import db, plugins


class Duplicate(Exception):
    """The user already has this paper."""

    def __init__(self, paper_id: UUID | None, prompt_versions: store.Versions | None = None):
        self.paper_id = paper_id
        self.prompt_versions = prompt_versions or {}


def add(
    user_id: str,
    file_name: str,
    file: bytes,
    one_at_a_time: AbstractContextManager | None = None,
    **compare_options,
) -> tuple[UUID, store.Versions]:
    """Save the paper with a PENDING check for each idea and portfolio, and return its ID and the prompts used.
    Call `send_waiting` in the watchlist checks' and the search's worker.py afterwards.

    Raises Duplicate, pdf.Unreadable, paper_check.NotResearch, kimi.KimiUnavailable, or store.PromptUnavailable, and then
    nothing is saved.
    The user's model compares it with papers that look alike; without a key, those are taken as different.
    `one_at_a_time` is a lock, for adding several of a user's papers at once: two of them could be the same.
    """
    file_hash = hashlib.sha256(file).hexdigest()
    _refuse_copy(user_id, file_hash=file_hash)
    pages = pdf.read_pages(file)
    text_hash = duplicates.hash_text(pages)
    _refuse_copy(user_id, text_hash=text_hash)
    with ThreadPoolExecutor() as pool:
        embedding = pool.submit(duplicates.embed, pages)
        name, prompt_versions = paper_check.check_paper(user_id, file_name, pages)
    embedding = embedding.result()

    with one_at_a_time or nullcontext():
        similar = []
        if embedding:
            with db.connect() as conn:
                similar = duplicates.find_similar(conn, user_id, embedding)
        if similar and (model := _compare_model(user_id)):
            same, compare_versions = duplicates.find_same(model, pages, similar, **compare_options)
            prompt_versions |= compare_versions
            if same:
                raise Duplicate(same, prompt_versions)
        try:
            paper_id = _save(user_id, file_name, name, file, file_hash, pages, text_hash, embedding, prompt_versions)
        except UniqueViolation as error:  # the same paper, added twice at the same moment
            _refuse_copy(user_id, file_hash=file_hash, text_hash=text_hash)
            raise Duplicate(None, prompt_versions) from error
    return paper_id, prompt_versions


def _compare_model(user_id: str) -> llm_access.ResearchModel | None:
    try:
        return llm_access.model_for(user_id, "PAPER_DUPLICATES")
    except plugins.KeyRejected:
        return None


def _refuse_copy(user_id: str, file_hash: str | None = None, text_hash: str | None = None) -> None:
    with db.connect() as conn:
        same = conn.execute(
            "SELECT id FROM research_papers WHERE user_id = %s AND (file_hash = %s OR text_hash = %s)",
            (user_id, file_hash, text_hash),
        ).fetchone()
    if same:
        raise Duplicate(same["id"])


def _save(
    user_id: str,
    file_name: str,
    research_paper_name: str | None,
    file: bytes,
    file_hash: str,
    pages: list[str],
    text_hash: str | None,
    embedding: str | None,
    prompt_versions: store.Versions,
) -> UUID:
    key = storage.save_paper(user_id, file, pages)
    try:
        with db.connect() as conn:
            checks.lock_user(conn, user_id)
            paper_id = conn.execute(
                """
                INSERT INTO research_papers
                    (user_id, file_name, research_paper_name, s3_key, file_hash, text_hash, embedding, prompt_versions)
                VALUES (%s, %s, %s, %s, %s, %s, %s::vector, %s) RETURNING id
                """,
                (
                    user_id,
                    file_name,
                    research_paper_name,
                    key,
                    file_hash,
                    text_hash,
                    embedding,
                    Jsonb(prompt_versions),
                ),
            ).fetchone()["id"]
            checks.add_for_paper(conn, user_id, paper_id)
            portfolio_checks.add_for_paper(conn, user_id, paper_id)
            items.save(conn, user_id, "RESEARCH_PAPER", paper_id)
        return paper_id
    except Exception:
        storage.delete_paper(key)
        raise

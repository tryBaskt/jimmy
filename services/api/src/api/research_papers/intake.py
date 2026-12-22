"""What every paper goes through before it's saved, whether the user uploaded it or it came from their email."""

import hashlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, nullcontext
from uuid import UUID

from psycopg.errors import UniqueViolation

from api import pdf
from api.plugins import llm_access
from api.portfolio_checks import checks as portfolio_checks
from api.research_papers import duplicates, paper_check, storage
from api.watchlist_checks import checks
from jimmy_common import db


class Duplicate(Exception):
    """The user already has this paper."""

    def __init__(self, paper_id: UUID | None):
        self.paper_id = paper_id


def add(
    user_id: str,
    file_name: str,
    file: bytes,
    model: llm_access.ResearchModel | None,
    one_at_a_time: AbstractContextManager | None = None,
    **compare_options,
) -> UUID:
    """Save the paper with a PENDING check for each idea and portfolio, and return its ID. Call `worker.send_waiting` afterwards.

    Raises Duplicate, pdf.Unreadable, paper_check.NotResearch, or kimi.KimiUnavailable, and then nothing is saved.
    `model` compares it with papers that look alike; without one, those are taken as different.
    `one_at_a_time` is a lock, for adding several of a user's papers at once: two of them could be the same.
    """
    file_hash = hashlib.sha256(file).hexdigest()
    _refuse_copy(user_id, file_hash=file_hash)
    pages = pdf.read_pages(file)
    text_hash = duplicates.hash_text(pages)
    _refuse_copy(user_id, text_hash=text_hash)
    with ThreadPoolExecutor() as pool:
        embedding = pool.submit(duplicates.embed, pages)
        paper_check.check_paper(file_name, pages)
    embedding = embedding.result()

    with one_at_a_time or nullcontext():
        if model and embedding:
            with db.connect() as conn:
                similar = duplicates.find_similar(conn, user_id, embedding)
            if same := duplicates.find_same(model, pages, similar, **compare_options):
                raise Duplicate(same)
        try:
            return _save(user_id, file_name, file, file_hash, pages, text_hash, embedding)
        except UniqueViolation as error:  # the same paper, added twice at the same moment
            _refuse_copy(user_id, file_hash=file_hash, text_hash=text_hash)
            raise Duplicate(None) from error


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
    file: bytes,
    file_hash: str,
    pages: list[str],
    text_hash: str | None,
    embedding: str | None,
) -> UUID:
    key = storage.save_paper(user_id, file, pages)
    try:
        with db.connect() as conn:
            checks.lock_user(conn, user_id)
            paper_id = conn.execute(
                """
                INSERT INTO research_papers (user_id, file_name, s3_key, file_hash, text_hash, embedding)
                VALUES (%s, %s, %s, %s, %s, %s::vector) RETURNING id
                """,
                (user_id, file_name, key, file_hash, text_hash, embedding),
            ).fetchone()["id"]
            checks.add_for_paper(conn, user_id, paper_id)
            portfolio_checks.add_for_paper(conn, user_id, paper_id)
        return paper_id
    except Exception:
        storage.delete_paper(key)
        raise

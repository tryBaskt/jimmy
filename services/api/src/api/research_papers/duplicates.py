"""Spots a paper the user already has, when the files are different: a copy with another name or date stamped on it, or one
from another website.

The same words are the same paper. Otherwise, vectors find the papers that look most like it, and the user's own model
compares them.
"""

import difflib
import hashlib
import json
import logging
import re
from uuid import UUID

import psycopg
from pydantic import BaseModel

from api import titan
from api.exchanges import Exchange
from api.plugins import llm_access
from api.prompts import store
from api.research_papers import storage

log = logging.getLogger(__name__)

# Titan reads up to 8,192 tokens, and a page of numbers has far more tokens per character than a page of words
EMBEDDING_CHARACTERS = 15_000

CLOSEST = 3
# From 0 to 1. Only papers at least this similar are worth asking the model about.
SIMILAR = 0.85

START_CHARACTERS = 3_000
DIFFERENCE_CHARACTERS = 20_000

ANSWER_FORMAT = {
    "type": "object",
    "properties": {"same_paper": {"type": "string", "enum": ["YES", "NO", "UNSURE"]}},
    "required": ["same_paper"],
    "additionalProperties": False,
}


class _Answer(BaseModel):
    same_paper: str


def hash_text(pages: list[str]) -> str | None:
    """The same for two copies with the same words, whatever is stamped on every page."""
    letters = re.sub(r"[\W_]+", "", " ".join(_lines(pages))).lower()
    return hashlib.sha256(letters.encode()).hexdigest() if letters else None


def embed(pages: list[str]) -> str | None:
    """The paper's vector, as text for Postgres, or None if Titan can't make it."""
    text = "\n".join(_lines(pages))[:EMBEDDING_CHARACTERS]
    if not text:
        return None
    try:
        return titan.embed([text])[0]
    except titan.TitanUnavailable as error:
        # Not worth refusing the paper for
        log.warning("Titan didn't answer: %s", error)
        return None


def find_similar(conn: psycopg.Connection, user_id: str, embedding: str) -> list[dict]:
    return conn.execute(
        """
        SELECT id, s3_key FROM (
            SELECT id, s3_key, 1 - (embedding <=> %s::vector) AS similarity
            FROM research_papers WHERE user_id = %s AND embedding IS NOT NULL
        ) papers
        WHERE similarity >= %s
        ORDER BY similarity DESC LIMIT %s
        """,
        (embedding, user_id, SIMILAR, CLOSEST),
    ).fetchall()


def find_same(
    model: llm_access.ResearchModel, pages: list[str], similar: list[dict], **options
) -> tuple[UUID | None, store.Versions]:
    """The ID of the similar paper that is obviously the same as this one."""
    prompt_versions = {}
    for paper in similar:
        try:
            prompt = store.load("check_possible_duplicate")
            is_same = _is_same(model, prompt, storage.read_pages(paper["s3_key"]), pages, options)
        except (*llm_access.ERRORS, ValueError) as error:
            # Better to have it twice than not at all
            log.warning("Couldn't compare two papers: %s", type(error).__name__)
            continue
        prompt_versions = store.versions(prompt)
        if is_same:
            return paper["id"], prompt_versions
    return None, prompt_versions


def _is_same(
    model: llm_access.ResearchModel, prompt: store.Prompt, saved: list[str], new: list[str], options: dict
) -> bool:
    saved_lines, new_lines = _lines(saved), _lines(new)
    changes = [
        line
        for line in difflib.unified_diff(saved_lines, new_lines, lineterm="", n=0)
        if not line.startswith(("---", "+++", "@@"))
    ]
    files = {
        "file_a": {"pages": len(saved), "start": "\n".join(saved)[:START_CHARACTERS]},
        "file_b": {"pages": len(new), "start": "\n".join(new)[:START_CHARACTERS]},
        "only_in_a": "\n".join(line[1:] for line in changes if line[0] == "-")[:DIFFERENCE_CHARACTERS],
        "only_in_b": "\n".join(line[1:] for line in changes if line[0] == "+")[:DIFFERENCE_CHARACTERS],
    }
    exchange = Exchange("RESEARCH_PAPERS", store.versions(prompt))
    answer = model.ask(prompt.text, json.dumps(files, ensure_ascii=False), ANSWER_FORMAT, exchange, **options)
    return _Answer.model_validate_json(answer).same_paper == "YES"


def without_repeated_lines(pages: list[str]) -> list[str]:
    """Each page without the lines that are on every page, such as who the copy was made for."""
    split = [[" ".join(line.split()) for line in page.splitlines()] for page in pages]
    with_text = [set(page) for page in split if any(page)]
    repeated = set.intersection(*with_text) - {""} if len(with_text) > 2 else set()
    return ["\n".join(line for line in page if line not in repeated) for page in split]


def _lines(pages: list[str]) -> list[str]:
    return [line for page in without_repeated_lines(pages) for line in page.split("\n") if line]

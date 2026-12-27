"""What the AI is asked for each user, and what it answers. Jimmy learns about them from their questions (`learning/`).

All of it goes in one file in S3, with a short record in the exchanges table. API keys are never part of it.

Questions to Jimmy are exchanges too, but `chats/` saves those, because they start out unanswered.
"""

import json
import logging
import os
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from api import uploads
from api.prompts.store import Versions
from jimmy_common import db

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Exchange:
    """What a feature says about a question it's about to ask."""

    feature: Literal["EMAIL_SCANS", "LEARNING", "NOTES", "PORTFOLIOS", "RESEARCH_PAPERS", "WATCHLIST"]
    prompt_versions: Versions
    pdf_key: str | None = None  # where S3 has the PDF that goes along with the question
    # Emails, refused files, positions, and trades aren't kept after they're used, so the parts that hold them aren't saved
    leave_out: tuple[Literal["question", "answer"], ...] = ()
    id: UUID = field(default_factory=uuid4)


def save(
    user_id: str, exchange: Exchange, llm_model: str, instructions: str, question: str, answer: str | None
) -> None:
    """`answer` is None if the model didn't give one. The feature carries on if this fails."""
    content = {"instructions": instructions, "question": question, "pdf_key": exchange.pdf_key, "answer": answer}
    content |= dict.fromkeys(exchange.leave_out) | {"left_out": exchange.leave_out}
    s3_key = key_for(user_id, exchange.id)
    try:
        write(s3_key, content)
        with db.connect() as conn:
            conn.execute(
                """
                INSERT INTO exchanges (id, user_id, feature, status, s3_key, llm_model, prompt_versions)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    exchange.id,
                    user_id,
                    exchange.feature,
                    "FAILED" if answer is None else "DONE",
                    s3_key,
                    llm_model,
                    Jsonb(exchange.prompt_versions),
                ),
            )
    except Exception:
        log.exception("Couldn't save an exchange")


def key_for(user_id: str, exchange_id: UUID) -> str:
    return f"exchanges/{user_id}/{exchange_id}.json"


def write(s3_key: str, content: dict) -> None:
    uploads.s3().put_object(
        Bucket=os.environ["EXCHANGES_BUCKET"],
        Key=s3_key,
        Body=json.dumps(content, ensure_ascii=False).encode(),
        ContentType="application/json",
    )


def read(s3_key: str) -> dict:
    return json.loads(uploads.s3().get_object(Bucket=os.environ["EXCHANGES_BUCKET"], Key=s3_key)["Body"].read())


def add_outcome(conn: psycopg.Connection, exchange_id: UUID, outcome: dict[str, str]) -> None:
    conn.execute("UPDATE exchanges SET outcome = outcome || %s WHERE id = %s", (Jsonb(outcome), exchange_id))

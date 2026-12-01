"""
A sync as a LangGraph graph:

    listing -> screening -> reading -> extracting -> scoring

Every step works from the database, so it also finishes anything an earlier sync left half-done, and LangGraph
checkpoints after each step so a crashed task resumes where it stopped.
"""

import logging
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import TypedDict

from jimmy_core.crypto import decrypt
from jimmy_core.gmail import Gmail
from jimmy_core.storage import get_document, put_object
from langgraph.graph import END, START, StateGraph

from . import repository
from .extraction import VERSION as EXTRACTOR_VERSION
from .extraction import extract
from .judge import JUDGE_VERSION, context_blocks, fingerprint, judge
from .models import Judgement
from .screening import screen

log = logging.getLogger(__name__)

MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_PDFS = 3
WORKERS = 4  # Gmail calls are also throttled in jimmy_core.gmail


class SyncState(TypedDict, total=False):
    sync_id: str
    user_id: str


def _gmail(user_id: str) -> Gmail:
    connection = repository.get_connection(user_id)
    if not connection or connection["status"] != "connected":
        raise RuntimeError("Gmail is not connected.")
    return Gmail(decrypt(connection["refresh_token_cipher"], {"user_id": user_id}))


def _prefix(user_id: str, message_id: str) -> str:
    return f"runs/{user_id}/research/{message_id}/"


def listing(state: SyncState) -> SyncState:
    sync_id, user_id = state["sync_id"], state["user_id"]
    repository.set_sync_status(sync_id, "listing")
    sync = repository.get_sync(sync_id)
    ids = _gmail(user_id).list_ids(after=sync["window_start"])
    new = repository.insert_new_ids(user_id, sync_id, ids)
    repository.add_counts(sync_id, listed=new)
    return {}


def screening(state: SyncState) -> SyncState:
    sync_id, user_id = state["sync_id"], state["user_id"]
    repository.set_sync_status(sync_id, "screening")
    pending = repository.pending_screening(user_id)
    gmail = _gmail(user_id)
    for start in range(0, len(pending), 200):
        chunk = pending[start : start + 200]
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            metas = list(pool.map(gmail.metadata, chunk))
        results = screen(metas)
        repository.save_screening(user_id, results)
        repository.add_counts(sync_id, research=sum(1 for _, is_research, _ in results if is_research))
    return {}


def reading(state: SyncState) -> SyncState:
    sync_id, user_id = state["sync_id"], state["user_id"]
    repository.set_sync_status(sync_id, "reading")
    gmail = _gmail(user_id)

    def fetch(message_id: str) -> None:
        message = gmail.full(message_id)
        prefix = _prefix(user_id, message_id)
        put_object(prefix + "body.txt", message.text.encode(), "text/plain; charset=utf-8")
        pdfs = [a for a in message.attachments if a.filename.lower().endswith(".pdf") and a.size <= MAX_PDF_BYTES]
        for i, attachment in enumerate(pdfs[:MAX_PDFS]):
            put_object(
                f"{prefix}attachment-{i}.pdf", gmail.attachment(message_id, attachment.attachment_id), "application/pdf"
            )
        repository.mark_fetched(user_id, message_id)

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(fetch, repository.research_to_fetch(user_id)))
    return {}


def extracting(state: SyncState) -> SyncState:
    sync_id, user_id = state["sync_id"], state["user_id"]
    repository.set_sync_status(sync_id, "extracting")

    def work(row: dict) -> None:
        prefix = _prefix(user_id, row["gmail_message_id"])
        text = get_document(prefix + "body.txt").decode("utf-8", errors="replace")
        pdfs = []
        for i in range(MAX_PDFS):
            try:
                pdfs.append(get_document(f"{prefix}attachment-{i}.pdf"))
            except Exception:  # noqa: BLE001 - no more attachments
                break
        item = extract(row["subject"] or "", row["from_address"] or "", text, pdfs)
        repository.save_research_item(user_id, row["gmail_message_id"], row["received_at"], prefix, item,
                                      EXTRACTOR_VERSION)  # fmt: skip

    with ThreadPoolExecutor(max_workers=4) as pool:
        for future in [pool.submit(work, row) for row in repository.research_to_extract(user_id)]:
            try:
                future.result()
            except Exception:  # noqa: BLE001 - one bad email must not fail the sync; it is retried next time
                log.exception("Extraction failed")
    return {}


def place(judgements: list[Judgement], items: dict[str, dict], first_feed: bool, next_seq: int):
    """
    Gives new items their permanent timeline position. A normal sync is one batch, most relevant first.
    The very first sync (6 months of mail) becomes one batch per day so history reads newest day first.
    """
    if not first_feed:
        ordered = sorted(judgements, key=lambda j: (-j.score, -items[j.item_id]["received_at"].timestamp()))
        return [(j, next_seq, rank) for rank, j in enumerate(ordered, start=1)]
    by_day: dict = defaultdict(list)
    for j in judgements:
        by_day[items[j.item_id]["received_at"].date()].append(j)
    placed = []
    for offset, day in enumerate(sorted(by_day)):  # oldest day first, so the newest day gets the highest batch_seq
        ordered = sorted(by_day[day], key=lambda j: (-j.score, -items[j.item_id]["received_at"].timestamp()))
        placed += [(j, next_seq + offset, rank) for rank, j in enumerate(ordered, start=1)]
    return placed


def scoring(state: SyncState) -> SyncState:
    sync_id, user_id = state["sync_id"], state["user_id"]
    repository.set_sync_status(sync_id, "scoring")
    blocks = context_blocks(user_id)
    if not blocks:
        raise RuntimeError("Build your investor profile first.")
    inputs = fingerprint(blocks)

    new_items = repository.items_to_score(user_id)
    if new_items:
        first_feed = not repository.has_feed(user_id)
        judgements = judge(new_items, blocks)
        placed = place(judgements, {i["id"]: i for i in new_items}, first_feed, repository.next_batch_seq(user_id))
        repository.insert_judgements(user_id, sync_id, placed, JUDGE_VERSION, inputs)
        repository.add_counts(sync_id, scored=len(placed))

    stale = repository.items_to_rejudge(user_id, JUDGE_VERSION, inputs)
    if stale:
        repository.update_judgements(user_id, judge(stale, blocks), JUDGE_VERSION, inputs)

    repository.set_sync_status(sync_id, "succeeded")
    return {}


def build_graph() -> StateGraph:
    graph = StateGraph(SyncState)
    steps = [("listing", listing), ("screening", screening), ("reading", reading), ("extracting", extracting),
             ("scoring", scoring)]  # fmt: skip
    for name, fn in steps:
        graph.add_node(name, fn)
    graph.add_edge(START, "listing")
    for (a, _), (b, _) in zip(steps, steps[1:], strict=False):
        graph.add_edge(a, b)
    graph.add_edge("scoring", END)
    return graph

"""Makes items searchable. Each PENDING item is put on a queue, and a Lambda splits it into passages, with a vector for each."""

import hashlib
import logging
import os
from collections.abc import Callable
from uuid import UUID

from api import sqs, titan
from api.notes import searchable as notes
from api.portfolios import searchable as portfolios
from api.research_papers import searchable as research_papers
from api.search import items
from api.search.passages import Content
from api.watchlist import searchable as watchlist
from jimmy_common import db

log = logging.getLogger(__name__)

# How each feature gives an item's text, by the item's ID in that feature. None if it's gone.
READERS: dict[items.Type, Callable[[UUID], Content | None]] = {
    "RESEARCH_PAPER": research_papers.read,
    "NOTE": notes.read,
    "WATCHLIST": watchlist.read,
    "PORTFOLIO": portfolios.read,
}

# A note is saved at almost every pause, so the saves until then share one run
NOTE_SECONDS = 30
# Titan limits the tokens in each minute, so a long paper can have to wait
TITAN_TRIES = 8


def send_waiting() -> None:
    """Call this after adding or changing items. Sends any that aren't on the queue yet, including ones missed earlier."""
    try:
        with db.connect() as conn:
            waiting = items.mark_sent(conn)
            for is_note, delay in ((False, 0), (True, NOTE_SECONDS)):
                messages = [
                    ({"item_id": str(item["id"])}, item["user_id"])
                    for item in waiting
                    if (item["type"] == "NOTE") == is_note
                ]
                sqs.send(os.environ["SEARCH_ITEMS_QUEUE_URL"], messages, delay)
    except Exception:
        # The items are already saved, and these are sent the next time
        log.exception("Could not send the items waiting to be made searchable")


def handler(event: dict, _context) -> dict:
    """The Lambda."""
    return sqs.receive(
        event,
        os.environ["SEARCH_ITEMS_QUEUE_URL"],
        lambda message, tries: make_searchable(UUID(message["item_id"]), tries),
    )


def make_searchable(item_id: UUID, tries: int = 1) -> None:
    with db.connect() as conn:
        item = items.find_pending(conn, item_id)
    if not item:  # done, or deleted
        return
    status = "FAILED"
    if tries <= sqs.MAX_TRIES:
        try:
            _split(item)
            status = "DONE"
        except Exception as error:
            log.exception("Couldn't make item %s searchable", item_id)
            if tries < sqs.MAX_TRIES:
                raise sqs.TryAgain from error
    with db.connect() as conn:
        items.finish(conn, item, status)
    send_waiting()


def _split(item: dict) -> None:
    content = READERS[item["type"]](item["source_id"])
    if not content:
        with db.connect() as conn:
            items.delete(conn, item["type"], item["source_id"])
        return
    with db.connect() as conn:
        saved = items.list_saved(conn, item["id"])
    kept, new = {}, []
    for passage in {passage.text: passage for passage in content.passages}.values():  # each text once
        if id := saved.get(hashlib.md5(passage.text.encode()).hexdigest()):
            kept[id] = passage
        else:
            new.append(passage)
    vectors = titan.embed([passage.text for passage in new], TITAN_TRIES)
    with db.connect() as conn:
        items.replace_passages(conn, item, content, kept, list(zip(new, vectors)))

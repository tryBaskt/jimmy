"""Shows what the model is doing and writing on the user's open pages, while it's still at it.

It's only for show: the finished answer is saved, and pages fetch that. So nothing here can stop an answer.
"""

import logging
import time
from threading import Event, Thread
from typing import Self

from pydantic_core import from_json

from api import sockets

log = logging.getLogger(__name__)

SEND_SECONDS = 0.15
# How often to look for pages that were opened in the meantime
LOOK_SECONDS = 2


class LiveAnswer:
    """Sends in a thread of its own, so that a slow page doesn't hold up the model."""

    def __init__(self, user_id: str, message: dict):
        """`message` says which answer it is, and goes along with the text each time."""
        self.user_id = user_id
        self.message = message
        self.steps: list[str] = []  # a short line for each
        self.seconds: int | None = None  # how long the steps took. None until it starts to answer.
        self.reply = ""  # its JSON so far
        self.started = time.monotonic()
        self.sent: dict | None = None
        self.pages: list[dict] = []
        self.look_at = 0.0
        self.done = Event()

    def __enter__(self) -> Self:
        Thread(target=self._work, daemon=True).start()
        return self

    def __exit__(self, *_) -> None:
        self.done.set()

    def add_step(self, step: str) -> None:
        step = step.strip().removesuffix(".")
        self.seconds, self.reply = None, ""  # what it wrote before this wasn't its answer
        if step not in self.steps[-1:]:
            self.steps.append(step)

    def write(self, reply: str) -> None:
        self.reply = reply
        if self.seconds is None:
            self.seconds = round(time.monotonic() - self.started)

    def _work(self) -> None:
        while not self.done.wait(SEND_SECONDS):
            try:
                self._send()
            except Exception:
                log.exception("Couldn't show an answer while it's being written")

    def _send(self) -> None:
        """Pages get all of the text each time, so one that missed some catches up."""
        written = _read(self.reply)
        text = {"answer": written.get("answer") or "", "passage": written.get("passage") or None}
        latest = {"steps": [*self.steps], "seconds": self.seconds} | text
        if latest == self.sent or not (self.steps or self.reply):
            return
        if time.monotonic() >= self.look_at:
            self.pages = sockets.find_open(self.user_id)
            self.look_at = time.monotonic() + LOOK_SECONDS
        sockets.send_to(self.pages, self.message | latest)
        self.sent = latest


def _read(reply: str) -> dict:
    """The fields in JSON that isn't finished."""
    try:
        written = from_json(reply, allow_partial="trailing-strings")
    except ValueError:  # there's nothing yet, or it's a few words before it uses a tool
        return {}
    return written if isinstance(written, dict) else {}

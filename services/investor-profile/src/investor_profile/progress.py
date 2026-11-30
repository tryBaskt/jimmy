"""
Progress reporting. The web app polls runs.status and run_events while a profile is generated.

Statuses: queued → parsing → classifying → enriching → writing_profile → succeeded | failed
"""

import logging

from . import repository

log = logging.getLogger(__name__)


class Progress:
    def __init__(self, run_id: str):
        self.run_id = run_id
        self.status = "queued"

    def step(self, status: str, message: str) -> None:
        """Moves the run to a new status and records why."""
        self.status = status
        repository.set_status(self.run_id, status)
        self.event(message)

    def event(self, message: str) -> None:
        """A progress message within the current status, e.g. 'Enriched 120 of 347 trades'."""
        log.info("[%s] %s", self.status, message)
        repository.add_event(self.run_id, self.status, message)

    def fail(self, error: str) -> None:
        repository.set_status(self.run_id, "failed", error[:2000])
        repository.add_event(self.run_id, "failed", "Something went wrong while building the profile.")

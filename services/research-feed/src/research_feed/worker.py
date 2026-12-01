"""
Entry point of the Fargate task. The dispatcher Lambda starts one task per sync with SYNC_ID and USER_ID set.

    python -m research_feed.worker
"""

import logging
import os
import sys

from jimmy_core.db import conninfo, wait_until_ready
from jimmy_core.gmail import GmailAuthError
from langgraph.checkpoint.postgres import PostgresSaver

from . import repository
from .pipeline import build_graph

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("research_feed.worker")


def main() -> int:
    sync_id, user_id = os.environ.get("SYNC_ID"), os.environ.get("USER_ID")
    if not sync_id or not user_id:
        log.error("SYNC_ID and USER_ID must be set.")
        return 2

    wait_until_ready()
    repository.apply_migrations()
    sync = repository.get_sync(sync_id)
    if not sync or sync["user_id"] != user_id:
        log.error("Sync %s not found for this user.", sync_id)
        return 2
    if sync["status"] in ("succeeded", "failed"):
        log.info("Sync %s already finished (%s).", sync_id, sync["status"])
        return 0

    try:
        with PostgresSaver.from_conn_string(conninfo()) as checkpointer:
            checkpointer.setup()
            graph = build_graph().compile(checkpointer=checkpointer)
            config = {"configurable": {"thread_id": f"sync-{sync_id}"}}
            resume = graph.get_state(config).next
            graph.invoke(None if resume else {"sync_id": sync_id, "user_id": user_id}, config)
        return 0
    except GmailAuthError as error:
        repository.set_connection_status(user_id, "expired")
        repository.set_sync_status(sync_id, "failed", str(error))
        return 1
    except Exception as error:  # noqa: BLE001 - record any failure on the sync so the web app can show it
        log.exception("Sync %s failed", sync_id)
        repository.set_sync_status(sync_id, "failed", f"{type(error).__name__}: {error}"[:2000])
        return 1


if __name__ == "__main__":
    sys.exit(main())

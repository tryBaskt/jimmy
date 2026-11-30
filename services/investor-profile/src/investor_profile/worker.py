"""
Entry point of the Fargate task. The dispatcher Lambda starts one task per run with RUN_ID and USER_ID set.

    python -m investor_profile.worker
"""

import logging
import os
import sys

from jimmy_core.db import conninfo, wait_until_ready
from langgraph.checkpoint.postgres import PostgresSaver

from . import repository
from .pipeline import build_graph
from .progress import Progress

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("investor_profile.worker")


def main() -> int:
    run_id, user_id = os.environ.get("RUN_ID"), os.environ.get("USER_ID")
    if not run_id or not user_id:
        log.error("RUN_ID and USER_ID must be set.")
        return 2

    wait_until_ready()
    repository.apply_migrations()
    run = repository.get_run(run_id)
    if not run or run["user_id"] != user_id:
        log.error("Run %s not found for this user.", run_id)
        return 2
    if run["status"] in ("succeeded", "failed"):
        log.info("Run %s already finished (%s).", run_id, run["status"])
        return 0

    progress = Progress(run_id)
    try:
        with PostgresSaver.from_conn_string(conninfo()) as checkpointer:
            checkpointer.setup()
            graph = build_graph().compile(checkpointer=checkpointer)
            config = {"configurable": {"thread_id": run_id}}
            # Resume from the last checkpoint if this run was interrupted; otherwise start fresh.
            resume = graph.get_state(config).next
            graph.invoke(None if resume else {"run_id": run_id, "user_id": user_id}, config)
        return 0
    except Exception as error:  # noqa: BLE001 - record any failure on the run so the web app can show it
        log.exception("Run %s failed", run_id)
        progress.fail(f"{type(error).__name__}: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())

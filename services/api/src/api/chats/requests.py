"""Hands questions over to the agent: puts them on its queue, and starts its service if it's stopped."""

import logging
import os

import boto3

from api import sqs
from jimmy_common import db

log = logging.getLogger(__name__)


def send_waiting() -> None:
    """Puts every question that isn't on the queue yet there, including ones missed earlier. The queue works through each
    chat's questions in order."""
    try:
        with db.connect() as conn:
            waiting = conn.execute(
                """
                UPDATE exchanges SET sent_at = now()
                WHERE id IN (
                    SELECT id FROM exchanges WHERE status = 'PENDING' AND sent_at IS NULL FOR UPDATE SKIP LOCKED
                )
                RETURNING id, chat_id, created_at
                """
            ).fetchall()
            waiting.sort(key=lambda row: row["created_at"])
            messages = [({"exchange_id": str(row["id"])}, str(row["chat_id"])) for row in waiting]
            sqs.send(os.environ["JIMMY_REQUESTS_QUEUE_URL"], messages)
    except Exception:
        # The questions are already saved, and these are sent the next time
        log.exception("Could not send the questions waiting for Jimmy")


def wake_agent() -> None:
    """A queue can't start the agent's service, so the API does."""
    if "AGENT_SERVICE" not in os.environ:  # when running locally, the agent is part of the API
        return
    cluster, service = os.environ["ECS_CLUSTER"], os.environ["AGENT_SERVICE"]
    try:
        ecs = boto3.client("ecs")
        if ecs.describe_services(cluster=cluster, services=[service])["services"][0]["desiredCount"] == 0:
            ecs.update_service(cluster=cluster, service=service, desiredCount=1)
    except Exception:
        log.exception("Could not start the agent")

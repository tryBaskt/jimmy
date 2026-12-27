"""Work that runs in Lambdas, handed over in SQS messages. Each message is one piece of work, given by its ID."""

import json
import logging
from collections.abc import Callable
from itertools import batched

import boto3

log = logging.getLogger(__name__)

MAX_TRIES = 3
RETRY_SECONDS = 60


class TryAgain(Exception):
    """The work failed for now, such as when a provider is down."""


def send(queue_url: str, messages: list[tuple[dict, str]], delay_seconds: int = 0) -> None:
    """Send (message, user ID) pairs. SQS uses the user ID to give users turns.

    For Jimmy's queue, it's the chat's ID, and SQS keeps each chat's messages in order. That queue can't have a delay."""
    for batch in batched(messages, 10):
        answer = boto3.client("sqs").send_message_batch(
            QueueUrl=queue_url,
            Entries=[
                {
                    "Id": str(number),
                    "MessageBody": json.dumps(message),
                    "MessageGroupId": user_id,
                }
                | ({"DelaySeconds": delay_seconds} if delay_seconds else {})
                for number, (message, user_id) in enumerate(batch)
            ],
        )
        if failed := answer.get("Failed"):
            raise RuntimeError(f"SQS refused {len(failed)} messages: {failed[0]['Code']}")


def receive(event: dict, queue_url: str, work: Callable[[dict, int], None]) -> dict:
    """Run a Lambda's one message. `work` gets the message, and which try this is.

    A try over MAX_TRIES means that the Lambda was cut off each time, so `work` should only record the failure.
    """
    [record] = event["Records"]
    tries = int(record["attributes"]["ApproximateReceiveCount"])
    try:
        work(json.loads(record["body"]), tries)
    except TryAgain:
        # Otherwise SQS would wait until the Lambda's longest possible run is over
        boto3.client("sqs").change_message_visibility(
            QueueUrl=queue_url, ReceiptHandle=record["receiptHandle"], VisibilityTimeout=RETRY_SECONDS * tries
        )
        return {"batchItemFailures": [{"itemIdentifier": record["messageId"]}]}
    return {"batchItemFailures": []}

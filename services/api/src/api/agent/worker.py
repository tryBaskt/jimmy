"""Takes questions off Jimmy's queue, answers them, and tells the user's open pages.

SQS hands out each chat's questions in order. If the service stops in the middle of one, SQS hands it out again.
"""

import json
import logging
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Event, Thread
from uuid import UUID

import boto3

from api import exchanges, sockets, sqs
from api.agent.answer import HISTORY, answer
from api.agent.live import LiveAnswer
from api.chats import chats
from api.notes import comments
from api.plugins import llm_access
from api.search import items
from api.search import worker as search
from jimmy_common import db, idle

log = logging.getLogger(__name__)

# Almost all of the time goes to waiting for the model
AT_ONCE = 10
# How long SQS waits for the service to say that it's still working on a question, and how often it says so
HIDDEN_SECONDS = 120
SAY_SO_SECONDS = 40

WENT_WRONG = "Something went wrong."
NOTHING_TO_SAY = "There was nothing to say."


class _TakenOut(Exception):
    """The thought isn't in the note anymore, or the user dismissed it."""


def start() -> None:
    client = boto3.client("sqs")
    for _ in range(AT_ONCE):
        Thread(target=_work, args=(client,), daemon=True).start()


def _work(client) -> None:
    while True:
        try:
            take_one(client)
        except Exception:
            log.exception("Couldn't work on a question")
            time.sleep(5)


def take_one(client, wait_seconds: int = 20) -> bool:
    """Waits for a question and answers it. False if none came."""
    url = os.environ["JIMMY_REQUESTS_QUEUE_URL"]
    found = client.receive_message(
        QueueUrl=url,
        MaxNumberOfMessages=1,
        WaitTimeSeconds=wait_seconds,
        VisibilityTimeout=HIDDEN_SECONDS,
        MessageSystemAttributeNames=["ApproximateReceiveCount"],
    ).get("Messages")
    if not found:
        return False
    [message] = found
    with idle.busy(), _keep_hidden(client, url, message["ReceiptHandle"]):
        tries = int(message["Attributes"]["ApproximateReceiveCount"])
        handle(UUID(json.loads(message["Body"])["exchange_id"]), tries)
        client.delete_message(QueueUrl=url, ReceiptHandle=message["ReceiptHandle"])
    return True


@contextmanager
def _keep_hidden(client, url: str, receipt: str) -> Iterator[None]:
    done = Event()

    def say_so() -> None:
        while not done.wait(SAY_SO_SECONDS):
            try:
                client.change_message_visibility(QueueUrl=url, ReceiptHandle=receipt, VisibilityTimeout=HIDDEN_SECONDS)
            except Exception:
                log.exception("Couldn't tell SQS that a question is still being worked on")

    Thread(target=say_so, daemon=True).start()
    try:
        yield
    finally:
        done.set()


def handle(exchange_id: UUID, tries: int = 1) -> None:
    exchange = chats.find_pending(exchange_id)
    if not exchange:  # already answered
        return
    user_id, chat_id = exchange["user_id"], exchange["chat_id"]
    # The libraries have already tried again where that could help, and the user is waiting
    problem, answered, model_name, note = None, None, exchange["llm_model"], None
    if exchange["deleted"]:
        problem = "The chat was deleted."
    elif tries > sqs.MAX_TRIES:  # the service was cut off each time
        problem = WENT_WRONG
    else:
        try:
            model = llm_access.model_for(user_id, "JIMMY")
            if not model:
                raise llm_access.NoKey
            model_name = model.model
            asked = exchanges.read(exchange["s3_key"])
            question, note = asked["question"], asked.get("note")
            which = {"question_id": str(exchange_id)}
            if note:
                comment_id = comments.find_open(exchange_id)
                if not comment_id:
                    raise _TakenOut
                which = {"comment_id": str(comment_id)}
            history = chats.list_questions(chat_id, answered_only=True, newest=HISTORY)
            with LiveAnswer(user_id, which) as live:
                answered = answer(model, question, history, live, note)
            _save_answer(exchange["s3_key"], question, answered, live)
            if note and answered.is_empty:  # not an answer, so that it's not in the chat, in searches, or learned from
                problem = NOTHING_TO_SAY
        except _TakenOut:
            problem = "The words aren't in the note anymore."
        except llm_access.NoKey:
            problem = "You don't have an Anthropic or OpenAI key saved."
        except tuple(llm_access.ERRORS) as error:
            problem = llm_access.ERRORS[type(error)]
        except Exception:
            log.exception("Couldn't answer a question")
            problem = WENT_WRONG
    with db.connect() as conn:
        chats.finish(conn, exchange_id, model_name, answered.prompt_versions if answered else {}, problem)
        if not problem:
            items.save(conn, user_id, "CHAT", chat_id)
        if problem == NOTHING_TO_SAY:
            comments.stay_quiet(conn, exchange_id)
        elif answered and note:
            written_in = next(p["text"] for p in note["paragraphs"] if p["paragraph"] == note["written_in"])
            comments.save_answer(
                conn,
                exchange_id,
                answered.text,
                answered.passage,
                answered.edits,
                written_in,
                model_name,
                answered.prompt_versions,
            )
    if not problem:
        search.send_waiting()
    if not exchange["deleted"]:
        _tell(user_id, chat_id, exchange["note_id"])


def _save_answer(s3_key: str, question: str, answered, live: LiveAnswer) -> None:
    """What the model got goes in a file of their own. It can be long, and opening a chat doesn't need it."""
    steps_key = s3_key.removesuffix(".json") + "-steps.json"
    exchanges.write(steps_key, answered.steps)
    sources = [source.model_dump(mode="json") for source in answered.sources]
    edits = [
        f'I suggested changing "{edit.old_text}" to "{edit.new_text}".'
        if edit.new_text
        else f'I suggested removing "{edit.old_text}".'
        for edit in answered.edits
    ]
    text = "\n\n".join(filter(None, [answered.text, answered.passage, *edits]))
    content = {"question": question, "answer": text, "sources": sources, "steps": live.steps, "seconds": live.seconds}
    exchanges.write(s3_key, content | {"steps_key": steps_key})


def _tell(user_id: str, chat_id: UUID, note_id: UUID | None) -> None:
    message = {"chat_id": str(chat_id)} | ({"note_id": str(note_id)} if note_id else {})
    try:
        sockets.send(user_id, message)
    except Exception:
        log.exception("Couldn't tell the user's pages about an answer")

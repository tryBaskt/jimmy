"""The Lambda for the daily review. A schedule starts it once a day, and it puts each user with something new on its queue."""

import logging
import os

from api import sqs
from api.chats import requests
from api.learning import news, review
from api.plugins import llm_access
from api.portfolios import worker as portfolio_reports
from api.search import worker as search
from api.watchlist_checks import worker as watchlist_checks

log = logging.getLogger(__name__)


def handler(event: dict, _context) -> dict:
    """It gets one of two messages:
    - {"daily": true}: send the message below for each user with something new, and work that was never put on its queue
    - {"user_id": ...}: review what's new about the user
    """
    return sqs.receive(event, os.environ["USER_REVIEWS_QUEUE_URL"], _work)


def _work(message: dict, tries: int) -> None:
    if "user_id" not in message:
        sqs.send(os.environ["USER_REVIEWS_QUEUE_URL"], [({"user_id": id}, id) for id in news.list_users()])
        for feature in (watchlist_checks, portfolio_reports, search, requests):
            feature.send_waiting()
    elif tries <= sqs.MAX_TRIES:
        _review(message["user_id"], tries)


def _review(user_id: str, tries: int) -> None:
    try:
        review.run(user_id)
    except tuple(llm_access.ERRORS) as error:
        # Tomorrow's review starts from the same place
        log.warning("Couldn't review a user: %s", type(error).__name__)
        if isinstance(error, llm_access.TEMPORARY) and tries < sqs.MAX_TRIES:
            raise sqs.TryAgain from error

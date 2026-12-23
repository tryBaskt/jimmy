"""Shut the ECS service down when nothing has happened for a while. The gateway Lambda starts it again."""

import asyncio
import logging
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock

import boto3

IDLE_SECONDS = 90 * 60
CHECK_SECONDS = 60

log = logging.getLogger(__name__)

_lock = Lock()
_active = 0
_last_used = time.monotonic()


@contextmanager
def busy() -> Iterator[None]:
    """Keep the service up while this block runs. Wrap every request and every background job in it."""
    global _active, _last_used
    with _lock:
        _active += 1
    try:
        yield
    finally:
        with _lock:
            _active -= 1
            _last_used = time.monotonic()


def is_idle() -> bool:
    with _lock:
        return _active == 0 and time.monotonic() - _last_used >= IDLE_SECONDS


async def shut_down_when_idle() -> None:
    while True:
        await asyncio.sleep(CHECK_SECONDS)
        if is_idle():
            try:
                await asyncio.to_thread(_stop_service)
            except Exception:
                log.exception("Could not shut the service down; trying again in %s seconds", CHECK_SECONDS)


def _stop_service() -> None:
    boto3.client("ecs").update_service(
        cluster=os.environ["ECS_CLUSTER"], service=os.environ["ECS_SERVICE"], desiredCount=0
    )

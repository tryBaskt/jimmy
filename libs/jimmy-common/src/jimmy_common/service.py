"""The FastAPI setup every service starts from."""

import asyncio
import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, Request

from jimmy_common import db, idle


def create_app(name: str, migrations: Path | None, on_start: Callable[[], None] | None = None) -> FastAPI:
    """An app that updates its tables on start, answers /health, and shuts itself down when idle.

    `on_start` runs once the tables are ready. A service without tables of its own has no `migrations`.
    """

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if migrations:
            await asyncio.to_thread(db.migrate, name, migrations)
        if on_start:
            on_start()
        # Only ECS sets this, so nothing shuts down when running locally
        task = asyncio.create_task(idle.shut_down_when_idle()) if "ECS_SERVICE" in os.environ else None
        yield
        if task:
            task.cancel()

    app = FastAPI(title=name, lifespan=lifespan)

    @app.middleware("http")
    async def count_requests(request: Request, call_next):
        if request.url.path == "/health":  # ECS calls this all the time, so it doesn't count as use
            return await call_next(request)
        with idle.busy():
            return await call_next(request)

    @app.get("/health")
    def health() -> dict[str, bool]:
        return {"ok": True}

    return app


def _user_id(x_user_id: Annotated[str, Header()]) -> str:
    return x_user_id


# The signed-in user. The gateway sets this header from the Cognito token API Gateway has already checked,
# and only the gateway can reach the services.
UserId = Annotated[str, Depends(_user_id)]

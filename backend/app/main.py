"""FastAPI application. Run with: uvicorn app.main:create_app --factory"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, TimeoutError
from sqlalchemy.orm import Session

from app import __version__
from app.config import Settings
from app.db import get_session, make_engine

logger = logging.getLogger(__name__)
health = APIRouter(prefix="/health", tags=["health"])


@health.get("")
def is_alive() -> dict[str, str]:
    """The process is running. Never touches the database, so hosting checks let it sleep."""
    return {"status": "ok"}


@health.get("/ready", responses={503: {"description": "The database is unavailable"}})
def is_ready(session: Annotated[Session, Depends(get_session)]) -> dict[str, str]:
    """The process is running and the database answers."""
    session.execute(text("SELECT 1"))
    return {"status": "ready"}


def database_unavailable(request: Request, error: Exception) -> JSONResponse:
    """Log the cause and send the client a safe message without internal details."""
    logger.error("Database unavailable on %s: %s", request.url.path, error)
    return JSONResponse(
        {"detail": "The database is temporarily unavailable. Please try again."},
        status_code=503,
        headers={"Retry-After": "5"},
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        app.state.engine.dispose()

    app = FastAPI(title="Agent Run Observatory", version=__version__, lifespan=lifespan)
    app.state.engine = make_engine(settings.database_url.get_secret_value())
    app.add_exception_handler(OperationalError, database_unavailable)
    app.add_exception_handler(TimeoutError, database_unavailable)  # no free pooled connection
    app.include_router(health, prefix="/api/v1")
    return app

"""FastAPI application. Run with: uvicorn app.main:create_app --factory"""

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, TimeoutError

from app import __version__, analytics, auth, benchmarks, evaluations, projects, runs
from app.body_limit import LimitBodySize
from app.config import Settings
from app.db import make_engine
from app.demo import routes as demo
from app.dependencies import AppSettings, DbSession
from app.rate_limit import RateLimiter

logger = logging.getLogger(__name__)
health = APIRouter(prefix="/health", tags=["health"])


@health.get("")
def is_alive(settings: AppSettings) -> dict[str, str]:
    """The process is running. Never touches the database, so hosting checks let it sleep."""
    return {"status": "ok", "version": (settings.render_git_commit or "local")[:7]}


@health.get("/ready", responses={503: {"description": "The database is unavailable"}})
def is_ready(session: DbSession) -> dict[str, str]:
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


def invalid_request(request: Request, error: Exception) -> JSONResponse:
    """FastAPI's default repeats the submitted value, which could be a password."""
    assert isinstance(error, RequestValidationError)  # noqa: S101
    problems = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in error.errors()]
    return JSONResponse({"detail": problems}, status_code=422)


async def add_safety_headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Responses contain tokens and private traces, so nothing in between may store them.

    They are data, so a browser must never guess that one is a page or a script.
    """
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        app.state.engine.dispose()

    app = FastAPI(title="Agent Run Observatory", version=__version__, lifespan=lifespan)
    app.state.engine = make_engine(settings.database_url.get_secret_value())
    app.state.settings = settings
    app.state.rate_limiter = RateLimiter()
    app.add_middleware(LimitBodySize)
    app.middleware("http")(add_safety_headers)
    app.add_exception_handler(RequestValidationError, invalid_request)
    app.add_exception_handler(OperationalError, database_unavailable)
    app.add_exception_handler(TimeoutError, database_unavailable)  # no free pooled connection
    app.include_router(health, prefix="/api/v1")
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(projects.router, prefix="/api/v1")
    app.include_router(evaluations.router, prefix="/api/v1")
    app.include_router(runs.ingest, prefix="/api/v1")
    app.include_router(runs.read, prefix="/api/v1")
    app.include_router(analytics.router, prefix="/api/v1")
    app.include_router(benchmarks.router, prefix="/api/v1")
    app.include_router(demo.router, prefix="/api/v1")
    return app

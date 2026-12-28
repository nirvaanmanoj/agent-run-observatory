"""Database engine and connection handling."""

import logging
import time
from collections.abc import Iterator
from typing import Any

from fastapi import Request
from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def make_engine(database_url: str) -> Engine:
    """Create the connection pool. No connection is opened until it is first used."""
    connect_args: dict[str, Any] = {"connect_timeout": 10}  # a sleeping database needs time to wake
    if make_url(database_url).query.get("sslmode") in ("require", "verify-ca", "verify-full"):
        # Encryption alone does not prove who answers. This does: the server must know our password
        # and hold the same encrypted connection, so nobody can sit in between.
        connect_args["channel_binding"] = "require"
    return create_engine(
        database_url,
        # Test each pooled connection before use, so a database restart is invisible to requests.
        pool_pre_ping=True,
        pool_recycle=300,
        pool_size=5,
        max_overflow=5,
        connect_args=connect_args,
        hide_parameters=True,  # error messages go to the log, and values can be private
    )


def get_session(request: Request) -> Iterator[Session]:
    """Give each request its own session. Uncommitted work is rolled back."""
    with Session(request.app.state.engine, expire_on_commit=False) as session:
        yield session


def wait_for_database(engine: Engine, attempts: int = 6, first_delay: float = 0.5) -> None:
    """Wait for a sleeping or starting database, doubling the delay after each failure."""
    for attempt in range(1, attempts + 1):
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            return
        except OperationalError:
            if attempt == attempts:
                raise
            delay = first_delay * 2 ** (attempt - 1)
            logger.warning("Database not ready (attempt %d), retrying in %.1fs", attempt, delay)
            time.sleep(delay)

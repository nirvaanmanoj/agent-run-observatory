from typing import Any

import pytest
from app import db
from app.db import make_engine
from app.main import create_app
from conftest import make_settings
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

# Nothing listens on port 1, so every connection attempt fails.
UNREACHABLE = "postgresql+psycopg://someuser:hunter2@127.0.0.1:1/private_db"


def test_health_works_without_a_database() -> None:
    with TestClient(create_app(make_settings(UNREACHABLE))) as client:
        assert client.get("/api/v1/health").json() == {
            "status": "ok",
            "version": "local",
        }


def test_ready_when_the_database_answers(client: TestClient) -> None:
    response = client.get("/api/v1/health/ready")
    assert (response.status_code, response.json()) == (200, {"status": "ready"})


def test_not_ready_hides_connection_details() -> None:
    with TestClient(create_app(make_settings(UNREACHABLE))) as client:
        response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "5"
    for detail in ("hunter2", "someuser", "private_db", "127.0.0.1", "psycopg"):
        assert detail not in response.text


def test_recovers_after_the_database_drops_every_connection(
    client: TestClient, engine: Engine
) -> None:
    assert client.get("/api/v1/health/ready").status_code == 200  # leaves a pooled connection
    with engine.connect() as admin:
        dropped = admin.execute(
            text(
                "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity"
                " WHERE datname = current_database() AND pid <> pg_backend_pid()"
            )
        ).scalar_one()
    assert dropped >= 1
    assert client.get("/api/v1/health/ready").status_code == 200


def test_settings_do_not_print_the_password() -> None:
    assert "hunter2" not in repr(make_settings(UNREACHABLE))


def test_responses_are_never_stored_or_treated_as_pages(client: TestClient) -> None:
    for path in ("/api/v1/health", "/api/v1/auth/me", "/api/v1/missing"):
        headers = client.get(path).headers
        assert headers["Cache-Control"] == "no-store"
        assert headers["X-Content-Type-Options"] == "nosniff"


def test_database_errors_do_not_contain_private_values(engine: Engine) -> None:
    own = make_engine(engine.url.render_as_string(hide_password=False))
    with own.connect() as connection, pytest.raises(DBAPIError) as caught:
        connection.execute(text("SELECT CAST(:value AS integer) / 0"), {"value": 424242})
    own.dispose()
    assert "424242" not in str(caught.value)


@pytest.mark.parametrize(("query", "bound"), [("", False), ("?sslmode=require", True)])
def test_encrypted_connections_also_prove_who_the_server_is(
    query: str, bound: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    used: dict[str, Any] = {}
    monkeypatch.setattr(db, "create_engine", lambda url, **options: used.update(options))
    make_engine(UNREACHABLE + query)
    assert ("channel_binding" in used["connect_args"]) is bound

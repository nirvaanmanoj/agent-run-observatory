from app.main import create_app
from conftest import make_settings
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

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

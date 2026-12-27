from collections.abc import Iterator

import pytest
from alembic import command
from app.config import ENV_FILE, Settings
from app.db import make_engine
from app.main import create_app
from app.migrate import alembic_config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Engine, make_url, text


class TestSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")
    test_database_url: str


@pytest.fixture(scope="session")
def database_url() -> str:
    url = TestSettings().test_database_url
    # These tests erase the database, so refuse anything that is not clearly a test database.
    assert (make_url(url).database or "").endswith("_test"), "TEST_DATABASE_URL must end in _test"
    return url


@pytest.fixture(scope="session")
def engine(database_url: str) -> Iterator[Engine]:
    """An empty database, built only by running the migrations."""
    engine = make_engine(database_url)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    command.upgrade(alembic_config(database_url), "head")
    yield engine
    engine.dispose()


PAGE_HEADERS = {"Origin": "http://localhost:5173", "X-Requested-With": "XMLHttpRequest"}


def make_settings(database_url: str, **overrides: object) -> Settings:
    values = {"database_url": database_url, "secret_key": "test-key-" * 5, **overrides}
    return Settings(_env_file=None, **values)


@pytest.fixture
def app(engine: Engine, database_url: str) -> FastAPI:
    """The real application on an empty database."""
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
    return create_app(make_settings(database_url))


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    """A browser showing our dashboard."""
    with TestClient(app, headers=PAGE_HEADERS) as client:
        yield client


Headers = dict[str, str]


def bearer(token: str) -> Headers:
    return {"Authorization": f"Bearer {token}"}


def new_user(client: TestClient, email: str) -> Headers:
    """Register a user and return the headers that identify them."""
    account = {"email": email, "password": "correct horse battery"}
    response = client.post("/api/v1/auth/register", json=account)
    client.cookies.clear()
    return bearer(response.json()["access_token"])


def new_project(client: TestClient, user: Headers, name: str = "Demo") -> str:
    response = client.post("/api/v1/projects", json={"name": name}, headers=user)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def new_key(client: TestClient, user: Headers, project_id: str, scope: str = "ingest") -> Headers:
    response = client.post(
        f"/api/v1/projects/{project_id}/api-keys",
        json={"name": "test", "scope": scope},
        headers=user,
    )
    assert response.status_code == 201, response.text
    return bearer(response.json()["key"])

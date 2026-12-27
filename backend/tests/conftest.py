from collections.abc import Iterator

import pytest
from alembic import command
from app.config import ENV_FILE, Settings
from app.db import make_engine
from app.main import create_app
from app.migrate import alembic_config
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


@pytest.fixture
def client(engine: Engine, database_url: str) -> Iterator[TestClient]:
    with TestClient(create_app(Settings(database_url=database_url))) as client:
        yield client

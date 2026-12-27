import uuid
from collections.abc import Iterator

import pytest
from alembic import command
from app import db
from app.migrate import alembic_config
from app.models import Project, User
from sqlalchemy import Engine, inspect
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session  # never committed, so each test leaves the database unchanged


def test_migrations_match_the_models(engine: Engine, database_url: str) -> None:
    command.check(alembic_config(database_url))  # raises if a migration is missing


def test_migrations_can_be_undone_and_reapplied(engine: Engine, database_url: str) -> None:
    config = alembic_config(database_url)
    command.downgrade(config, "base")
    assert inspect(engine).get_table_names() == ["alembic_version"]
    command.upgrade(config, "head")
    assert {"users", "projects"} <= set(inspect(engine).get_table_names())


def test_email_is_unique_ignoring_case(session: Session) -> None:
    session.add(User(email="ada@example.com", password_hash="x"))
    session.flush()
    session.add(User(email="Ada@Example.com", password_hash="x"))
    with pytest.raises(IntegrityError):
        session.flush()


def test_project_needs_a_real_owner(session: Session) -> None:
    session.add(Project(owner_id=uuid.uuid4(), name="orphan"))
    with pytest.raises(IntegrityError):
        session.flush()


def test_waiting_for_the_database_backs_off_then_gives_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    delays: list[float] = []
    monkeypatch.setattr(db.time, "sleep", delays.append)
    engine = db.make_engine("postgresql+psycopg://u:p@127.0.0.1:1/none")
    with pytest.raises(OperationalError):
        db.wait_for_database(engine, attempts=3)
    assert delays == [0.5, 1.0]

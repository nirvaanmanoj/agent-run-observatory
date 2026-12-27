"""Bring the database up to the latest schema. Run with: python -m app.migrate"""

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config

from app.config import Settings
from app.db import make_engine, wait_for_database


def alembic_config(database_url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    config.attributes["database_url"] = database_url
    return config


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    database_url = Settings().database_url.get_secret_value()
    engine = make_engine(database_url)
    wait_for_database(engine)
    engine.dispose()
    command.upgrade(alembic_config(database_url), "head")


if __name__ == "__main__":
    main()

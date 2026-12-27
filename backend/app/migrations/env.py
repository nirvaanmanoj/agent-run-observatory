"""Alembic entry point: connects migrations to our settings and models."""

from alembic import context
from app.config import Settings
from app.models import Base
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

database_url = (
    context.config.attributes.get("database_url") or Settings().database_url.get_secret_value()
)

with create_engine(database_url, poolclass=NullPool).connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()

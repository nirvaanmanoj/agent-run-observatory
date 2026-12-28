"""Limits that keep the small free database from filling up, which would break every page."""

import json

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import CriteriaVersion, Project, Run

MAX_RUN_BYTES = 3_000_000  # reading or evaluating a run loads all of it into memory
MAX_USER_BYTES = 50_000_000
MAX_DATABASE_BYTES = 700_000_000  # the free plan stops accepting writes at 1 GB


def size_of(value: object) -> int:
    return len(json.dumps(value, default=str))


def require_free_space(db: Session) -> None:
    if (db.scalar(select(func.pg_database_size(func.current_database()))) or 0) >= (
        MAX_DATABASE_BYTES
    ):
        raise HTTPException(409, "The server has no storage left for new data.")


def require_user_quota(db: Session, project_id: object) -> None:
    """Count every project of this project's owner, so more projects do not give more space."""
    owner = select(Project.owner_id).where(Project.id == project_id).scalar_subquery()
    projects = select(Project.id).where(Project.owner_id == owner)
    runs = select(func.sum(Run.stored_bytes)).where(Run.project_id.in_(projects))
    criteria = select(func.sum(func.pg_column_size(CriteriaVersion.definition))).where(
        CriteriaVersion.project_id.in_(projects)
    )
    if (db.scalar(runs) or 0) + (db.scalar(criteria) or 0) >= MAX_USER_BYTES:
        raise HTTPException(409, "This account has reached its storage limit.")

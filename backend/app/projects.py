"""Projects and their API keys."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, BeforeValidator, ConfigDict, StringConstraints
from sqlalchemy import func, select

from app.dependencies import CurrentUser, DbSession, OwnedProject
from app.models import ApiKey, Project
from app.security import API_KEY_PREFIX, hash_token, new_token

MAX_PROJECTS = 20
MAX_ACTIVE_KEYS = 20

router = APIRouter(prefix="/projects", tags=["projects"])


def without_null_characters(value: object) -> object:
    """PostgreSQL cannot store them. Runs before the length checks."""
    return value.replace("\x00", "") if isinstance(value, str) else value


Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    BeforeValidator(without_null_characters),
]


class NewProject(BaseModel):
    name: Name


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    created_at: datetime


class NewApiKey(BaseModel):
    name: Name
    scope: Literal["ingest", "manage"] = "ingest"


class ApiKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    scope: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class CreatedApiKey(ApiKeyOut):
    key: str  # shown only in this response


@router.post("", status_code=201)
def create_project(body: NewProject, user: CurrentUser, db: DbSession) -> ProjectOut:
    count = db.scalar(select(func.count()).where(Project.owner_id == user.id)) or 0
    if count >= MAX_PROJECTS:
        raise HTTPException(409, f"You can have at most {MAX_PROJECTS} projects.")
    project = Project(owner_id=user.id, name=body.name)
    db.add(project)
    db.commit()
    return ProjectOut.model_validate(project)


@router.get("")
def list_projects(user: CurrentUser, db: DbSession) -> list[ProjectOut]:
    projects = db.scalars(
        select(Project).where(Project.owner_id == user.id).order_by(Project.created_at, Project.id)
    )
    return [ProjectOut.model_validate(project) for project in projects]


@router.get("/{project_id}")
def get_project(project: OwnedProject) -> ProjectOut:
    return ProjectOut.model_validate(project)


@router.post("/{project_id}/api-keys", status_code=201)
def create_api_key(body: NewApiKey, project: OwnedProject, db: DbSession) -> CreatedApiKey:
    active = select(func.count()).where(
        ApiKey.project_id == project.id, ApiKey.revoked_at.is_(None)
    )
    if (db.scalar(active) or 0) >= MAX_ACTIVE_KEYS:
        raise HTTPException(409, f"A project can have at most {MAX_ACTIVE_KEYS} active keys.")
    secret = new_token(API_KEY_PREFIX)
    key = ApiKey(
        project_id=project.id,
        name=body.name,
        scope=body.scope,
        key_hash=hash_token(secret),
        prefix=secret[:12],
    )
    db.add(key)
    db.commit()
    return CreatedApiKey(**ApiKeyOut.model_validate(key).model_dump(), key=secret)


@router.get("/{project_id}/api-keys")
def list_api_keys(project: OwnedProject, db: DbSession) -> list[ApiKeyOut]:
    keys = db.scalars(
        select(ApiKey)
        .where(ApiKey.project_id == project.id)
        .order_by(ApiKey.created_at.desc(), ApiKey.id)
    )
    return [ApiKeyOut.model_validate(key) for key in keys]


@router.delete("/{project_id}/api-keys/{key_id}", status_code=204)
def revoke_api_key(key_id: uuid.UUID, project: OwnedProject, db: DbSession) -> None:
    key = db.scalar(select(ApiKey).where(ApiKey.id == key_id, ApiKey.project_id == project.id))
    if key is None:
        raise HTTPException(404, "API key not found.")
    if key.revoked_at is None:
        key.revoked_at = datetime.now(UTC)
        db.commit()

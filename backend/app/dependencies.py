"""Shared request checks: who is calling, and may they?"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import get_session
from app.models import ApiKey, LoginSession, Project, User
from app.rate_limit import RateLimiter
from app.security import API_KEY_PREFIX, hash_token, read_access_token

bearer = HTTPBearer(auto_error=False)


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_rate_limiter(request: Request) -> RateLimiter:
    return request.app.state.rate_limiter


DbSession = Annotated[Session, Depends(get_session)]
AppSettings = Annotated[Settings, Depends(get_settings)]
Limiter = Annotated[RateLimiter, Depends(get_rate_limiter)]
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


def unauthorized() -> HTTPException:
    return HTTPException(
        401, "Missing, invalid or expired credentials.", headers={"WWW-Authenticate": "Bearer"}
    )


def current_user(
    credentials: Credentials, session: DbSession, settings: AppSettings, limiter: Limiter
) -> User:
    """Check the token and its login session, so logout takes effect immediately."""
    ids = credentials and read_access_token(
        credentials.credentials, settings.secret_key.get_secret_value()
    )
    if not ids:
        raise unauthorized()
    user_id, session_id = ids
    limiter.check("user", str(user_id), limit=300, seconds=60)
    user = session.scalar(
        select(User)
        .join(LoginSession, LoginSession.user_id == User.id)
        .where(
            User.id == user_id,
            LoginSession.id == session_id,
            LoginSession.revoked_at.is_(None),
            LoginSession.expires_at > datetime.now(UTC),
        )
    )
    if user is None:
        raise unauthorized()
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def optional_api_key(
    credentials: Credentials, session: DbSession, limiter: Limiter
) -> ApiKey | None:
    """Return the active key in the Authorization header, or None if it holds something else."""
    if not credentials or not credentials.credentials.startswith(API_KEY_PREFIX):
        return None
    key = session.scalar(
        select(ApiKey).where(
            ApiKey.key_hash == hash_token(credentials.credentials), ApiKey.revoked_at.is_(None)
        )
    )
    if key is None:
        raise unauthorized()
    limiter.check("api_key", str(key.id), limit=600, seconds=60)
    now = datetime.now(UTC)
    if key.last_used_at is None or now - key.last_used_at > timedelta(hours=1):
        key.last_used_at = now  # at most hourly, to avoid a write on every request
        session.commit()
    return key


def required_api_key(key: Annotated[ApiKey | None, Depends(optional_api_key)]) -> ApiKey:
    if key is None:
        raise unauthorized()
    return key


def owned_project(project_id: uuid.UUID, user: CurrentUser, session: DbSession) -> Project:
    """The project, if the logged-in user owns it. 404 avoids revealing that it exists."""
    project = session.scalar(
        select(Project).where(Project.id == project_id, Project.owner_id == user.id)
    )
    if project is None:
        raise HTTPException(404, "Project not found.")
    return project


def managed_project(
    project_id: uuid.UUID,
    key: Annotated[ApiKey | None, Depends(optional_api_key)],
    credentials: Credentials,
    session: DbSession,
    settings: AppSettings,
    limiter: Limiter,
) -> Project:
    """The project, for its owner or for one of its "manage" API keys."""
    if key is None:
        return owned_project(
            project_id, current_user(credentials, session, settings, limiter), session
        )
    project = session.get(Project, project_id) if key.project_id == project_id else None
    if project is None:
        raise HTTPException(404, "Project not found.")
    if key.scope != "manage":
        raise HTTPException(403, "This API key can only send traces.")
    return project


# Any active key may send traces, and only to its own project.
IngestKey = Annotated[ApiKey, Depends(required_api_key)]
OwnedProject = Annotated[Project, Depends(owned_project)]
ManagedProject = Annotated[Project, Depends(managed_project)]

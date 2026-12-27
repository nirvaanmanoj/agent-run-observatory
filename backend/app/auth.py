"""Accounts and login sessions. The design is in docs/ARCHITECTURE.md, "Login sessions"."""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BaseModel, EmailStr, SecretStr, StringConstraints
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.dependencies import AppSettings, CurrentUser, DbSession, Limiter
from app.models import LoginSession, RefreshToken, User
from app.rate_limit import client_address
from app.security import (
    ACCESS_TOKEN_LIFETIME,
    create_access_token,
    hash_password,
    hash_token,
    new_token,
    verify_password,
)

logger = logging.getLogger(__name__)

SESSION_LIFETIME = timedelta(days=30)
REFRESH_TOKEN_LIFETIME = timedelta(days=7)


def require_trusted_page(
    request: Request,
    settings: AppSettings,
    origin: Annotated[str | None, Header()] = None,
    x_requested_with: Annotated[str | None, Header()] = None,
) -> None:
    """CSRF protection: only our own dashboard may call these routes from a browser."""
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if (
        origin not in settings.allowed_origins
        or x_requested_with != "XMLHttpRequest"
        or content_type != "application/json"
    ):
        raise HTTPException(403, "This request did not come from an allowed page.")


def limit_by_address(request: Request, limiter: Limiter) -> None:
    limiter.check("auth", client_address(request), limit=60, seconds=60)


router = APIRouter(prefix="/auth", tags=["auth"])
browser_only = [Depends(limit_by_address), Depends(require_trusted_page)]

Email = Annotated[EmailStr, StringConstraints(max_length=254), AfterValidator(str.lower)]


class NewAccount(BaseModel):
    email: Email
    password: Annotated[SecretStr, StringConstraints(min_length=12, max_length=128)]


class Login(BaseModel):
    email: Email
    password: Annotated[SecretStr, StringConstraints(max_length=128)]


class AccessToken(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 (a token type, not a password)
    expires_in: int = int(ACCESS_TOKEN_LIFETIME.total_seconds())


class Account(BaseModel):
    id: uuid.UUID
    email: str


def cookie_name(settings: Settings) -> str:
    # Browsers accept "__Host-" cookies only if they are Secure and tied to one exact host.
    return "__Host-refresh" if settings.is_production else "refresh"


def set_refresh_cookie(
    response: Response, token: str, expires: datetime, settings: Settings
) -> None:
    response.set_cookie(
        cookie_name(settings),
        token,
        expires=expires.astimezone(UTC),  # the database may answer in local time
        path="/",
        secure=settings.is_production,
        httponly=True,
        samesite="strict",
    )


def clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        cookie_name(settings),
        path="/",
        secure=settings.is_production,
        httponly=True,
        samesite="strict",
    )


def issue_tokens(
    db: Session, login: LoginSession, response: Response, settings: Settings
) -> AccessToken:
    """Add the next refresh token to a login session, save, and send both tokens."""
    token = new_token()
    expires = min(datetime.now(UTC) + REFRESH_TOKEN_LIFETIME, login.expires_at)
    db.add(RefreshToken(session_id=login.id, token_hash=hash_token(token), expires_at=expires))
    db.commit()
    set_refresh_cookie(response, token, expires, settings)
    return AccessToken(
        access_token=create_access_token(
            login.user_id, login.id, settings.secret_key.get_secret_value()
        )
    )


def start_session(db: Session, user: User, response: Response, settings: Settings) -> AccessToken:
    now = datetime.now(UTC)
    db.execute(
        delete(LoginSession).where(LoginSession.user_id == user.id, LoginSession.expires_at <= now)
    )
    login = LoginSession(user_id=user.id, expires_at=now + SESSION_LIFETIME)
    db.add(login)
    db.flush()
    return issue_tokens(db, login, response, settings)


@router.post("/register", status_code=201, dependencies=browser_only)
def register(
    body: NewAccount,
    request: Request,
    response: Response,
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
) -> AccessToken:
    if not settings.registration_open:
        raise HTTPException(403, "New accounts are closed at the moment.")
    limiter.check("register", client_address(request), limit=10, seconds=3600)
    user = User(email=body.email, password_hash=hash_password(body.password.get_secret_value()))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "An account with this email already exists.") from None
    return start_session(db, user, response, settings)


@router.post("/login", dependencies=browser_only)
def login(
    body: Login,
    request: Request,
    response: Response,
    db: DbSession,
    settings: AppSettings,
    limiter: Limiter,
) -> AccessToken:
    # Counting address and email together stops guessing without letting a stranger lock you out.
    limiter.check("login", client_address(request), body.email, limit=10, seconds=900)
    user = db.scalar(select(User).where(func.lower(User.email) == body.email))
    if (
        not verify_password(body.password.get_secret_value(), user and user.password_hash)
        or not user
    ):
        raise HTTPException(401, "Incorrect email or password.")
    return start_session(db, user, response, settings)


@router.post("/refresh", dependencies=browser_only, response_model=AccessToken)
def refresh(
    request: Request, response: Response, db: DbSession, settings: AppSettings
) -> AccessToken | JSONResponse:
    """Swap a refresh token for a new pair. Each refresh token works once."""
    rejected = JSONResponse({"detail": "Please log in again."}, status_code=401)
    clear_refresh_cookie(rejected, settings)

    token_hash = hash_token(request.cookies.get(cookie_name(settings), ""))
    session_id = db.scalar(
        select(RefreshToken.session_id).where(RefreshToken.token_hash == token_hash)
    )
    if session_id is None:
        return rejected
    # Lock the login session, so simultaneous requests are handled one after another.
    login = db.scalar(select(LoginSession).where(LoginSession.id == session_id).with_for_update())
    token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    now = datetime.now(UTC)
    if login is None or token is None or login.revoked_at or login.expires_at <= now:
        return rejected
    if token.used_at:
        login.revoked_at, login.revoked_reason = now, "token_reuse"
        db.commit()
        logger.warning("Refresh token reused: revoked session %s", login.id)
        return rejected
    if token.expires_at <= now:
        return rejected
    token.used_at = now
    return issue_tokens(db, login, response, settings)


@router.post("/logout", status_code=204, dependencies=browser_only)
def logout(request: Request, response: Response, db: DbSession, settings: AppSettings) -> None:
    token_hash = hash_token(request.cookies.get(cookie_name(settings), ""))
    login = db.scalar(
        select(LoginSession)
        .join(RefreshToken, RefreshToken.session_id == LoginSession.id)
        .where(RefreshToken.token_hash == token_hash)
        .with_for_update(of=LoginSession)
    )
    if login and not login.revoked_at:
        login.revoked_at, login.revoked_reason = datetime.now(UTC), "logout"
        db.commit()
    clear_refresh_cookie(response, settings)


@router.get("/me")
def me(user: CurrentUser) -> Account:
    return Account(id=user.id, email=user.email)

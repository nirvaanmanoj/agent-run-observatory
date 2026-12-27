"""Passwords and tokens. No database access here."""

import hashlib
import secrets
import threading
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

API_KEY_PREFIX = "aro_"
ACCESS_TOKEN_LIFETIME = timedelta(minutes=15)

# OWASP's minimum for Argon2id. Each hash uses 19 MB, so also limit how many run at once.
_hasher = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1)
_hash_slots = threading.BoundedSemaphore(4)
_UNKNOWN_USER_HASH = _hasher.hash(secrets.token_urlsafe())


def hash_password(password: str) -> str:
    with _hash_slots:
        return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Do the same work for an unknown user, so response time does not reveal who has an account."""
    with _hash_slots:
        try:
            _hasher.verify(password_hash or _UNKNOWN_USER_HASH, password)
        except VerificationError:
            return False
    return password_hash is not None


def new_token(prefix: str = "") -> str:
    """256 random bits: impossible to guess, so a fast hash is enough to store it safely."""
    return prefix + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_access_token(user_id: uuid.UUID, session_id: uuid.UUID, secret_key: str) -> str:
    now = datetime.now(UTC)
    claims = {
        "sub": str(user_id),
        "sid": str(session_id),
        "iat": now,
        "exp": now + ACCESS_TOKEN_LIFETIME,
    }
    return jwt.encode(claims, secret_key, algorithm="HS256")


def read_access_token(token: str, secret_key: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    """Return (user ID, session ID), or None if the token is invalid or expired."""
    try:
        claims = jwt.decode(
            token, secret_key, algorithms=["HS256"], options={"require": ["exp", "sub", "sid"]}
        )
        return uuid.UUID(claims["sub"]), uuid.UUID(claims["sid"])
    except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError):
        return None

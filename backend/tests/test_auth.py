import threading
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from app.main import create_app
from app.models import LoginSession, RefreshToken, User
from app.security import create_access_token
from conftest import PAGE_HEADERS, make_settings
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from pydantic import SecretStr, ValidationError
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

ACCOUNT = {"email": "ada@example.com", "password": "correct horse battery"}
AUTH = "/api/v1/auth"
PRODUCTION: dict[str, Any] = {
    "environment": "production",
    "allowed_origins": ["https://a.example"],
    "proxy_secret": "p" * 32,
    "database_url": "postgresql://u:p@db.example/x?sslmode=require&channel_binding=require",
}


def register(client: TestClient) -> str:
    response = client.post(f"{AUTH}/register", json=ACCOUNT)
    assert response.status_code == 201, response.text
    return response.json()["access_token"]


def me(client: TestClient, token: str) -> Response:
    return client.get(f"{AUTH}/me", headers={"Authorization": f"Bearer {token}"})


def refresh_with(client: TestClient, cookie: str) -> Response:
    client.cookies.clear()
    return client.post(f"{AUTH}/refresh", json={}, headers={"Cookie": f"refresh={cookie}"})


# --- accounts


def test_register_then_use_the_token(client: TestClient) -> None:
    response = me(client, register(client))
    assert response.json()["email"] == "ada@example.com"
    assert response.headers["Cache-Control"] == "no-store"


def test_only_hashes_are_stored(client: TestClient, engine: Engine) -> None:
    register(client)
    with Session(engine) as db:
        assert db.scalars(select(User.password_hash)).one().startswith("$argon2id$")
        assert db.scalars(select(RefreshToken.token_hash)).one() != client.cookies["refresh"]


def test_login_ignores_email_case(client: TestClient) -> None:
    register(client)
    response = client.post(f"{AUTH}/login", json={**ACCOUNT, "email": "ADA@Example.com"})
    assert response.status_code == 200


def test_same_email_cannot_register_twice(client: TestClient) -> None:
    register(client)
    again = client.post(f"{AUTH}/register", json={**ACCOUNT, "email": "ADA@example.com"})
    assert again.status_code == 409


def test_wrong_password_and_unknown_email_look_the_same(client: TestClient) -> None:
    register(client)
    wrong = client.post(f"{AUTH}/login", json={**ACCOUNT, "password": "not the password"})
    unknown = client.post(f"{AUTH}/login", json={**ACCOUNT, "email": "eve@example.com"})
    assert (wrong.status_code, wrong.json()) == (unknown.status_code, unknown.json())
    assert wrong.status_code == 401


def test_rejected_password_is_not_repeated_back(client: TestClient) -> None:
    response = client.post(f"{AUTH}/register", json={**ACCOUNT, "password": "hunter2"})
    assert response.status_code == 422
    assert "hunter2" not in response.text


# --- access tokens


def test_bad_access_tokens_are_rejected(client: TestClient, engine: Engine) -> None:
    good = register(client)
    key = "test-key-" * 5
    claims = jwt.decode(good, key, algorithms=["HS256"])
    past = datetime.now(UTC) - timedelta(minutes=1)
    bad = {
        "garbage": "abc",
        "expired": jwt.encode({**claims, "exp": past}, key, algorithm="HS256"),
        "wrong key": jwt.encode(claims, "another-key-" * 4, algorithm="HS256"),
        "unsigned": jwt.encode(claims, None, algorithm="none"),
        "no expiry": jwt.encode(
            {k: v for k, v in claims.items() if k != "exp"}, key, algorithm="HS256"
        ),
        "someone else's session": create_access_token(uuid.uuid4(), uuid.UUID(claims["sid"]), key),
    }
    assert me(client, good).status_code == 200
    assert {name: me(client, token).status_code for name, token in bad.items()} == dict.fromkeys(
        bad, 401
    )
    assert client.get(f"{AUTH}/me").status_code == 401


# --- refresh tokens


def test_refresh_rotates_the_token(client: TestClient) -> None:
    register(client)
    first = client.cookies["refresh"]
    response = client.post(f"{AUTH}/refresh", json={})
    assert response.status_code == 200
    assert client.cookies["refresh"] != first
    assert me(client, response.json()["access_token"]).status_code == 200


def test_reusing_a_token_ends_the_whole_session(client: TestClient, engine: Engine) -> None:
    access = register(client)
    stolen = client.cookies["refresh"]
    assert client.post(f"{AUTH}/refresh", json={}).status_code == 200
    newest = client.cookies["refresh"]

    reuse = refresh_with(client, stolen)
    assert reuse.status_code == 401
    assert 'refresh=""' in reuse.headers["set-cookie"]
    assert refresh_with(client, newest).status_code == 401  # the thief's or victim's newer token
    assert me(client, access).status_code == 401  # access stops at once, not after 15 minutes
    with Session(engine) as db:
        assert db.scalars(select(LoginSession.revoked_reason)).one() == "token_reuse"


def test_reuse_does_not_end_other_logins(client: TestClient) -> None:
    register(client)
    stolen = client.cookies["refresh"]
    client.post(f"{AUTH}/refresh", json={})
    other = client.post(f"{AUTH}/login", json=ACCOUNT).json()["access_token"]
    assert refresh_with(client, stolen).status_code == 401
    assert me(client, other).status_code == 200


def test_two_simultaneous_refreshes_cannot_both_win(app: FastAPI, engine: Engine) -> None:
    client = TestClient(app, headers=PAGE_HEADERS)
    register(client)
    cookie = client.cookies["refresh"]
    client.cookies.clear()
    start = threading.Barrier(2)
    statuses: list[int] = []

    def attempt() -> None:
        start.wait()
        response = client.post(f"{AUTH}/refresh", json={}, headers={"Cookie": f"refresh={cookie}"})
        statuses.append(response.status_code)

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(statuses) == [200, 401]
    with Session(engine) as db:
        assert db.scalars(select(LoginSession.revoked_reason)).one() == "token_reuse"


@pytest.mark.parametrize("model", [RefreshToken, LoginSession])
def test_expired_sessions_cannot_refresh(
    client: TestClient, engine: Engine, model: type[RefreshToken] | type[LoginSession]
) -> None:
    register(client)
    with engine.begin() as connection:
        connection.execute(update(model).values(expires_at=datetime.now(UTC)))
    assert client.post(f"{AUTH}/refresh", json={}).status_code == 401


def test_rotation_never_extends_the_session_limit(client: TestClient, engine: Engine) -> None:
    register(client)
    limit = datetime.now(UTC) + timedelta(hours=1)
    with engine.begin() as connection:
        connection.execute(update(LoginSession).values(expires_at=limit))
    assert client.post(f"{AUTH}/refresh", json={}).status_code == 200
    with Session(engine) as db:
        newest = db.scalars(select(RefreshToken).where(RefreshToken.used_at.is_(None))).one()
        assert newest.expires_at == limit


def test_logout_ends_the_session_immediately(client: TestClient) -> None:
    access = register(client)
    cookie = client.cookies["refresh"]
    assert client.post(f"{AUTH}/logout", json={}).status_code == 204
    assert "refresh" not in client.cookies
    assert me(client, access).status_code == 401
    assert refresh_with(client, cookie).status_code == 401


# --- cookies, CSRF and origins


def test_production_cookie_flags(app: FastAPI, database_url: str) -> None:
    # The local database has no TLS, so skip the check that production requires it.
    settings = make_settings(database_url).model_copy(
        update={"environment": "production", "allowed_origins": ["https://app.example.com"]}
    )
    headers = {**PAGE_HEADERS, "Origin": "https://app.example.com"}
    with TestClient(create_app(settings), "https://app.example.com", headers=headers) as client:
        cookie = client.post(f"{AUTH}/register", json=ACCOUNT).headers["set-cookie"]
        parts = {part.strip().split("=")[0].lower() for part in cookie.split(";")[1:]}
        assert cookie.startswith("__Host-refresh=")
        assert {"httponly", "secure", "samesite", "path", "expires"} <= parts
        assert "SameSite=strict" in cookie
        assert "Path=/;" in cookie
        assert "domain" not in parts
        assert client.post(f"{AUTH}/refresh", json={}).status_code == 200


@pytest.mark.parametrize("route", ["register", "login", "refresh", "logout"])
@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Origin": "http://localhost:5173.evil.example"},
        {"Origin": "https://localhost:5173"},
        {"Origin": "http://localhost:9999"},
        {"Origin": ""},
        {"X-Requested-With": ""},
        {"Content-Type": "text/plain"},
        {"Content-Type": "application/x-www-form-urlencoded"},
    ],
    ids=str,
)
def test_other_sites_cannot_use_auth_routes(
    client: TestClient, route: str, headers: dict[str, str]
) -> None:
    response = client.post(
        f"{AUTH}/{route}", content="{}", headers={"Content-Type": "application/json", **headers}
    )
    assert response.status_code == 403


def test_missing_origin_is_rejected(app: FastAPI) -> None:
    client = TestClient(app, headers={"X-Requested-With": "XMLHttpRequest"})
    assert client.post(f"{AUTH}/refresh", json={}).status_code == 403


def test_blocked_request_does_not_use_up_the_token(client: TestClient) -> None:
    register(client)
    blocked = client.post(f"{AUTH}/refresh", json={}, headers={"Origin": "https://evil.example"})
    assert blocked.status_code == 403
    assert client.post(f"{AUTH}/refresh", json={}).status_code == 200


@pytest.mark.parametrize(
    "settings",
    [
        {**PRODUCTION, "allowed_origins": ["http://localhost:5173"]},
        {**PRODUCTION, "proxy_secret": None},
        {**PRODUCTION, "proxy_secret": "short"},
        {**PRODUCTION, "database_url": "postgresql://unused"},
        {**PRODUCTION, "database_url": "postgresql://unused/x?sslmode=prefer"},
        {"allowed_origins": ["*"]},
        {"allowed_origins": ["https://*.example.com"]},
        {"allowed_origins": ["https://a.example/"]},
        {"secret_key": "short"},
    ],
    ids=str,
)
def test_unsafe_settings_refuse_to_start(settings: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        make_settings(**{"database_url": "postgresql+psycopg://unused", **settings})


def test_production_accepts_the_address_a_provider_shows() -> None:
    settings = make_settings(**PRODUCTION)
    assert settings.database_url.get_secret_value() == (
        "postgresql+psycopg://u:p@db.example/x?sslmode=require&channel_binding=require"
    )


# --- rate limits


def test_password_guessing_is_limited(client: TestClient) -> None:
    guess = {**ACCOUNT, "password": "wrong password"}
    statuses = [client.post(f"{AUTH}/login", json=guess).status_code for _ in range(11)]
    assert statuses == [401] * 10 + [429]
    limited = client.post(f"{AUTH}/login", json=guess)
    assert 0 < int(limited.headers["Retry-After"]) <= 900
    other = client.post(f"{AUTH}/login", json={**guess, "email": "bob@example.com"})
    assert other.status_code == 401  # other accounts are unaffected


@pytest.fixture
def change_settings(app: FastAPI) -> Iterator[Callable[..., None]]:
    """Change settings of the shared application, and put them back afterwards."""
    original = app.state.settings

    def change(**updates: object) -> None:
        app.state.settings = original.model_copy(update=updates)

    yield change
    app.state.settings = original


def test_limits_follow_the_visitor_address_only_with_the_proxy_secret(
    app: FastAPI, change_settings: Callable[..., None]
) -> None:
    secret = "s" * 32
    change_settings(proxy_secret=SecretStr(secret))
    guess = {**ACCOUNT, "password": "wrong password"}

    def attempt(address: str, given: str = secret, through: str = "10.0.0.1") -> int:
        client = TestClient(app, headers=PAGE_HEADERS, client=(through, 50000))
        headers = {"X-Client-Address": address, "X-Proxy-Secret": given}
        return client.post(f"{AUTH}/login", json=guess, headers=headers).status_code

    assert [attempt("203.0.113.1") for _ in range(11)] == [401] * 10 + [429]
    assert attempt("203.0.113.2") == 401  # another visitor is unaffected
    # Someone who skips the forwarder cannot escape the limit by inventing addresses, or by
    # arriving through different proxies of the hosting provider.
    direct = [attempt(f"198.51.100.{n}", "guess", f"10.0.0.{n}") for n in range(11)]
    assert direct == [401] * 10 + [429]


def test_registration_can_be_closed(app: FastAPI, change_settings: Callable[..., None]) -> None:
    change_settings(registration_open=False)
    client = TestClient(app, headers=PAGE_HEADERS)
    assert client.post(f"{AUTH}/register", json=ACCOUNT).status_code == 403


def test_one_user_cannot_flood_the_api(client: TestClient) -> None:
    token = register(client)
    statuses = {me(client, token).status_code for _ in range(300)}
    assert statuses == {200}
    assert me(client, token).status_code == 429

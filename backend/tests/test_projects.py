import uuid

import pytest
from app import projects
from app.models import ApiKey
from conftest import Headers, bearer, new_key, new_project, new_user
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

PROJECTS = "/api/v1/projects"


def project_routes(app: FastAPI) -> list[tuple[str, str]]:
    """Every (method, path) in the API that names a project, including ones added later."""
    return [
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        if "{project_id}" in path
        for method in methods
    ]


def call(client: TestClient, method: str, path: str, project_id: str, headers: Headers) -> int:
    url = path.replace("{project_id}", project_id)
    while "{" in url:  # fill any other ID with a random one
        url = url[: url.index("{")] + str(uuid.uuid4()) + url[url.index("}") + 1 :]
    body = None if method in ("GET", "DELETE") else {}
    return client.request(method, url, json=body, headers=headers).status_code


def test_every_project_route_hides_other_peoples_projects(app: FastAPI, client: TestClient) -> None:
    ada, eve = new_user(client, "ada@example.com"), new_user(client, "eve@example.com")
    adas = new_project(client, ada)
    eves = new_project(client, eve)
    outsiders = {
        "another user": (eve, 404),
        "another project's manage key": (new_key(client, eve, eves, "manage"), {404, 401}),
        "nobody": ({}, 401),
        "invalid token": (bearer("abc"), 401),
    }
    routes = project_routes(app)
    assert len(routes) >= 11
    for method, path in routes:
        for who, (headers, expected) in outsiders.items():
            status = call(client, method, path, adas, headers)
            allowed = expected if isinstance(expected, set) else {expected}
            assert status in allowed, f"{who} got {status} from {method} {path}"


def test_unknown_project_looks_like_someone_elses(client: TestClient) -> None:
    ada, eve = new_user(client, "ada@example.com"), new_user(client, "eve@example.com")
    real = client.get(f"{PROJECTS}/{new_project(client, ada)}", headers=eve)
    unknown = client.get(f"{PROJECTS}/{uuid.uuid4()}", headers=eve)
    assert (real.status_code, real.json()) == (unknown.status_code, unknown.json())


def test_users_list_only_their_own_projects(client: TestClient) -> None:
    ada, eve = new_user(client, "ada@example.com"), new_user(client, "eve@example.com")
    new_project(client, ada, "Ada's")
    new_project(client, eve, "Eve's")
    assert [p["name"] for p in client.get(PROJECTS, headers=ada).json()] == ["Ada's"]


@pytest.mark.parametrize("name", ["", "   ", "x" * 101, "\u0000"])
def test_project_name_is_validated(client: TestClient, name: str) -> None:
    ada = new_user(client, "ada@example.com")
    assert client.post(PROJECTS, json={"name": name}, headers=ada).status_code == 422


def test_project_limit(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(projects, "MAX_PROJECTS", 1)
    ada = new_user(client, "ada@example.com")
    new_project(client, ada)
    assert client.post(PROJECTS, json={"name": "Second"}, headers=ada).status_code == 409


def test_key_is_shown_once_and_stored_as_a_hash(client: TestClient, engine: Engine) -> None:
    ada = new_user(client, "ada@example.com")
    url = f"{PROJECTS}/{new_project(client, ada)}/api-keys"
    created = client.post(url, json={"name": "laptop"}, headers=ada).json()
    assert created["key"].startswith("aro_")
    assert created["scope"] == "ingest"  # the least powerful scope is the default
    listed = client.get(url, headers=ada)
    assert listed.json()[0]["prefix"] == created["key"][:12]
    assert created["key"] not in listed.text
    with Session(engine) as db:
        assert created["key"] not in db.scalars(select(ApiKey.key_hash)).one()


def test_api_keys_cannot_manage_keys_or_accounts(client: TestClient) -> None:
    ada = new_user(client, "ada@example.com")
    project = new_project(client, ada)
    key = new_key(client, ada, project, "manage")
    url = f"{PROJECTS}/{project}/api-keys"
    assert client.get(url, headers=key).status_code == 401
    assert client.post(url, json={"name": "more"}, headers=key).status_code == 401
    assert client.get("/api/v1/auth/me", headers=key).status_code == 401


def test_cannot_revoke_a_key_through_another_project(client: TestClient) -> None:
    ada, eve = new_user(client, "ada@example.com"), new_user(client, "eve@example.com")
    url = f"{PROJECTS}/{new_project(client, ada)}/api-keys"
    key_id = client.post(url, json={"name": "a"}, headers=ada).json()["id"]
    eves = f"{PROJECTS}/{new_project(client, eve)}/api-keys/{key_id}"
    assert client.delete(eves, headers=eve).status_code == 404
    assert client.get(url, headers=ada).json()[0]["revoked_at"] is None

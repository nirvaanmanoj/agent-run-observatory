"""Storing and reading comparisons. test_benchmark.py checks the numbers with real agents."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from app import benchmarks
from app.models import Run
from conftest import Headers, new_key
from httpx import Response
from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session
from test_runs import Sdk, new_sdk, sdk

__all__ = ["sdk"]  # a fixture used below


def finished(sdk: Sdk, **changes: object) -> str:
    run = sdk.start(**{"task_key": "t", **changes})
    sdk.finish(run, 0)
    return run


def url(sdk: Sdk, path: str = "") -> str:
    return f"/api/v1/projects/{sdk.project}/benchmarks{path}"


def create(sdk: Sdk, *runs: str, headers: Headers | None = None, **changes: object) -> Response:
    results = [{"run_id": run, "completed": True} for run in runs]
    body: dict[str, Any] = {"code_version": "abc", "environment": "test", "results": results}
    return sdk.client.post(url(sdk), json={**body, **changes}, headers=headers or sdk.owner)


def test_create_list_and_delete(sdk: Sdk, engine: Engine) -> None:
    first, second, unrelated = finished(sdk), finished(sdk), finished(sdk)
    created = create(sdk, first).json()
    newer = create(sdk, second, headers=new_key(sdk.client, sdk.owner, sdk.project, "manage"))
    assert newer.status_code == 201, newer.text
    listed = sdk.client.get(url(sdk), headers=sdk.owner).json()
    assert [item["id"] for item in listed] == [newer.json()["id"], created["id"]]

    path = url(sdk, f"/{created['id']}")
    assert sdk.client.get(path, headers=sdk.owner).json()["agents"][0]["runs"] == 1
    assert sdk.client.delete(path, headers=sdk.owner).status_code == 204
    assert sdk.client.get(path, headers=sdk.owner).status_code == 404
    with Session(engine) as db:  # its run is gone too, and no other
        assert {str(run) for run in db.scalars(select(Run.id))} == {second, unrelated}


def test_only_suitable_runs_are_accepted(sdk: Sdk) -> None:
    good = finished(sdk)
    stranger = new_sdk(sdk.client, "eve@example.com")
    assert create(sdk, good, good).status_code == 422
    assert create(sdk).status_code == 422
    assert create(sdk, good, finished(stranger)).status_code == 404
    assert create(sdk, good, sdk.start(task_key="t")).status_code == 409  # still running
    assert create(sdk, good, finished(sdk, task_key=None)).status_code == 409
    assert create(sdk, good, extra=1).status_code == 422
    # None of the failures above changed the good run.
    assert create(sdk, good).status_code == 201
    assert create(sdk, good).status_code == 409


def test_an_agents_key_cannot_grade_its_own_runs(sdk: Sdk) -> None:
    assert create(sdk, finished(sdk), headers=sdk.key).status_code == 403


def test_benchmarks_of_other_projects_are_hidden(sdk: Sdk) -> None:
    benchmark = create(sdk, finished(sdk)).json()["id"]
    stranger = new_sdk(sdk.client, "eve@example.com")
    path = url(stranger, f"/{benchmark}")  # their own project, someone else's benchmark
    assert sdk.client.get(path, headers=stranger.owner).status_code == 404
    assert sdk.client.delete(path, headers=stranger.owner).status_code == 404
    assert sdk.client.get(url(sdk, f"/{benchmark}"), headers=sdk.owner).status_code == 200


def test_benchmark_runs_do_not_expire(sdk: Sdk, engine: Engine) -> None:
    kept, _ = finished(sdk), finished(sdk)
    create(sdk, kept)
    with Session(engine) as db:
        db.execute(update(Run).values(expires_at=datetime.now(UTC) - timedelta(days=1)))
        db.commit()
    newest = sdk.start()  # starting a run removes expired ones
    with Session(engine) as db:
        assert {str(run) for run in db.scalars(select(Run.id))} == {kept, newest}


def test_benchmark_limit(sdk: Sdk, engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(benchmarks, "MAX_BENCHMARKS", 1)
    assert create(sdk, finished(sdk)).status_code == 201
    assert create(sdk, finished(sdk)).status_code == 409
    with Session(engine) as db:
        assert db.scalar(select(func.count(Run.benchmark_id))) == 1

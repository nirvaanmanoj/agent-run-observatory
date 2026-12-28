"""Limits that protect the small database."""

from typing import Any

import pytest
from app import runs, storage
from fastapi import HTTPException
from sqlalchemy.orm import Session
from test_runs import Sdk, an_event, new_sdk, sdk

__all__ = ["sdk"]  # a fixture used below


def big_event(sequence: int) -> dict[str, Any]:
    return an_event(sequence, output="x" * 5_000)


def test_a_full_run_refuses_events_but_still_finishes(
    sdk: Sdk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runs, "MAX_RUN_BYTES", 12_000)
    run = sdk.start()
    first = big_event(1)
    assert sdk.send(run, first).status_code == 200
    assert sdk.send(run, first).status_code == 200  # a retry is not counted twice
    assert sdk.send(run, big_event(2)).status_code == 200
    assert sdk.send(run, big_event(3)).status_code == 413
    assert sdk.finish(run, 3, dropped_events=1).json() == {"trace_complete": False}
    assert sdk.read(run)["verdict"] == "unverified"  # lost data is not held against the agent


def test_storage_is_limited_per_user_across_projects(
    sdk: Sdk, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = sdk.start()
    sdk.send(run, big_event(1))
    monkeypatch.setattr(storage, "MAX_USER_BYTES", 5_000)
    assert sdk.register("11111111-1111-1111-1111-111111111111").status_code == 409
    assert sdk.send(run, an_event(2)).status_code == 409
    assert sdk.finish(run, 1).status_code == 200
    second = sdk.client.post("/api/v1/projects", json={"name": "Two"}, headers=sdk.owner).json()
    url = f"/api/v1/projects/{second['id']}/api-keys"
    key = sdk.client.post(url, json={"name": "k"}, headers=sdk.owner).json()["key"]
    other = Sdk(sdk.client, {"Authorization": f"Bearer {key}"}, sdk.owner, second["id"])
    assert other.register("22222222-2222-2222-2222-222222222222").status_code == 409
    new_sdk(sdk.client, "eve@example.com").start()  # other people are unaffected


def test_a_nearly_full_database_accepts_no_new_data(
    sdk: Sdk, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = sdk.start()
    monkeypatch.setattr(storage, "MAX_DATABASE_BYTES", 1)
    assert sdk.register("11111111-1111-1111-1111-111111111111").status_code == 409
    assert sdk.finish(run, 0).status_code == 200  # runs in progress can still end
    base = f"/api/v1/projects/{sdk.project}"
    assert sdk.client.put(f"{base}/criteria/a", json={}, headers=sdk.owner).status_code == 409
    url = f"{base}/runs/{run}/evaluations"
    assert sdk.client.post(url, headers=sdk.owner).status_code == 409
    assert sdk.read(run)["status"] == "succeeded"


def test_criteria_and_evaluations_count_as_stored_data(
    sdk: Sdk, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = f"/api/v1/projects/{sdk.project}"
    run = sdk.start()
    sdk.send(run, *(an_event(n, name=f"tool-{n}", status="error") for n in range(1, 51)))
    before = used(sdk)
    sdk.finish(run, 50)
    after_evaluation = used(sdk)
    assert after_evaluation > before + 5_000  # 50 findings

    body = {"evidence": [{"description": f"{n} proof", "step": "s"} for n in range(50)]}
    sdk.client.put(f"{base}/criteria/a", json=body, headers=sdk.owner)
    assert used(sdk) > after_evaluation

    monkeypatch.setattr(storage, "MAX_USER_BYTES", used(sdk))
    assert sdk.client.put(f"{base}/criteria/b", json={}, headers=sdk.owner).status_code == 409
    url = f"{base}/runs/{run}/evaluations"
    assert sdk.client.post(url, headers=sdk.owner).status_code == 409


def used(sdk: Sdk) -> int:
    """The smallest limit that would still accept new data, found by trying."""
    engine = sdk.client.app.state.engine  # type: ignore[attr-defined]
    low, high = 0, storage.MAX_USER_BYTES
    with Session(engine) as db:
        while low < high:
            middle = (low + high) // 2
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(storage, "MAX_USER_BYTES", middle)
                try:
                    storage.require_user_quota(db, sdk.project)
                    high = middle
                except HTTPException:
                    low = middle + 1
    return low - 1

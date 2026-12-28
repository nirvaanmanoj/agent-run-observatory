import json
import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from app import runs
from app.models import Event, Run
from conftest import Headers, new_key, new_project, new_user
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session

RUNS = "/api/v1/runs"
START = datetime(2026, 1, 1, tzinfo=UTC)


def an_event(sequence: int, **changes: object) -> dict[str, Any]:
    return {
        "type": "step_finished",
        "event_id": str(uuid.uuid4()),
        "sequence": sequence,
        "step_id": str(uuid.uuid4()),
        "kind": "tool",
        "name": "run_tests",
        "occurred_at": START.isoformat(),
        "status": "ok",
        "duration_ms": 12.5,
        **changes,
    }


@dataclass
class Sdk:
    """Sends requests the way the SDK will."""

    client: TestClient
    key: Headers
    owner: Headers
    project: str

    def start(self, run_id: str | None = None, **changes: object) -> str:
        run_id = run_id or str(uuid.uuid4())
        response = self.register(run_id, **changes)
        assert response.status_code == 201, response.text
        return run_id

    def register(self, run_id: str, **changes: object) -> Response:
        body = {
            "id": run_id,
            "task": "Fix the bug",
            "agent_name": "fixer",
            "started_at": START.isoformat(),
            **changes,
        }
        return self.client.post(RUNS, json=body, headers=self.key)

    def send(self, run_id: str, *events: dict[str, Any]) -> Response:
        return self.client.post(
            f"{RUNS}/{run_id}/events", json={"events": list(events)}, headers=self.key
        )

    def finish(self, run_id: str, last: int, **changes: object) -> Response:
        body = {
            "status": "succeeded",
            "finished_at": START.isoformat(),
            "duration_ms": 100,
            "last_sequence": last,
            **changes,
        }
        return self.client.post(f"{RUNS}/{run_id}/finish", json=body, headers=self.key)

    def read(self, run_id: str) -> dict[str, Any]:
        url = f"/api/v1/projects/{self.project}/runs/{run_id}"
        response = self.client.get(url, headers=self.owner)
        assert response.status_code == 200, response.text
        return response.json()

    def list(self, **params: object) -> dict[str, Any]:
        url = f"/api/v1/projects/{self.project}/runs"
        response = self.client.get(url, params=params, headers=self.owner)
        assert response.status_code == 200, response.text
        return response.json()


def new_sdk(client: TestClient, email: str) -> Sdk:
    owner = new_user(client, email)
    project = new_project(client, owner)
    return Sdk(client, new_key(client, owner, project), owner, project)


@pytest.fixture
def sdk(client: TestClient) -> Iterator[Sdk]:
    yield new_sdk(client, "ada@example.com")


# --- the normal path


def test_trace_is_stored_and_read_back(sdk: Sdk) -> None:
    run = sdk.start(task_key="fix-bug", agent_config={"model": "scripted"})
    parent = str(uuid.uuid4())
    started = an_event(1, type="step_started", step_id=parent, kind="step", input={"a": [1]})
    child = an_event(2, parent_step_id=parent, output={"passed": 3})
    assert sdk.send(run, started, child).json() == {"accepted": 2, "duplicates": 0}
    assert sdk.finish(run, 2, final_response="Done").json() == {"trace_complete": True}

    trace = sdk.read(run)
    assert (trace["status"], trace["final_response"]) == ("succeeded", "Done")
    assert trace["last_sequence"] == 2
    assert (trace["task_key"], trace["agent_config"]) == ("fix-bug", {"model": "scripted"})
    assert trace["events"][0]["input"] == {"a": [1]}
    assert trace["events"][1]["parent_step_id"] == parent
    assert trace["events"][1]["output"] == {"passed": 3}


def test_events_are_ordered_by_sequence_not_arrival_or_clock(sdk: Sdk) -> None:
    run = sdk.start()
    for sequence in (3, 1, 2):
        clock = (START - timedelta(minutes=sequence)).isoformat()
        assert sdk.send(run, an_event(sequence, occurred_at=clock)).status_code == 200
    assert [event["sequence"] for event in sdk.read(run)["events"]] == [1, 2, 3]


# --- retries


def test_every_request_can_be_repeated(sdk: Sdk) -> None:
    run, events = sdk.start(), [an_event(1), an_event(2)]
    sdk.start(run)
    assert sdk.send(run, *events).json() == {"accepted": 2, "duplicates": 0}
    assert sdk.send(run, *events).json() == {"accepted": 0, "duplicates": 2}
    assert sdk.send(run, events[1], an_event(3)).json() == {"accepted": 1, "duplicates": 1}
    assert sdk.finish(run, 3).json() == sdk.finish(run, 3).json() == {"trace_complete": True}
    assert sdk.send(run, *events).json() == {"accepted": 0, "duplicates": 2}  # a late retry
    assert len(sdk.read(run)["events"]) == 3


def test_simultaneous_retries_store_each_event_once(sdk: Sdk, engine: Engine) -> None:
    run, events = sdk.start(), [an_event(i) for i in range(1, 21)]
    start = threading.Barrier(4)
    results: list[Response] = []

    def attempt() -> None:
        start.wait()
        results.append(sdk.send(run, *events))

    threads = [threading.Thread(target=attempt) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert [r.status_code for r in results] == [200] * 4
    assert sum(r.json()["accepted"] for r in results) == 20
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Event)) == 20


def test_two_events_cannot_share_a_sequence(sdk: Sdk) -> None:
    run = sdk.start()
    sdk.send(run, an_event(1))
    assert sdk.send(run, an_event(1), an_event(2)).status_code == 409
    assert len(sdk.read(run)["events"]) == 1  # the whole batch was refused
    assert sdk.send(run, an_event(5), an_event(5)).status_code == 422


def test_finished_runs_cannot_change(sdk: Sdk) -> None:
    run = sdk.start()
    sdk.finish(run, 0, status="failed", error="crashed")
    assert sdk.send(run, an_event(1)).status_code == 409
    assert sdk.finish(run, 0, status="succeeded").status_code == 409
    trace = sdk.read(run)
    assert (trace["status"], trace["error"], trace["events"]) == ("failed", "crashed", [])


# --- incomplete traces


@pytest.mark.parametrize(
    ("sequences", "last", "dropped", "complete"),
    [
        ([1, 2, 3], 3, 0, True),
        ([], 0, 0, True),
        ([1, 3], 3, 0, False),  # gap in the middle
        ([1, 2], 3, 0, False),  # last event missing
        ([2, 3], 3, 0, False),  # first event missing
        ([1, 2], 2, 1, False),  # the SDK says it dropped one
        ([1, 2, 3], 2, 0, False),  # the numbers disagree
        ([1, 4], 2, 0, False),  # right count, wrong events
    ],
)
def test_missing_events_are_noticed(
    sdk: Sdk, sequences: list[int], last: int, dropped: int, complete: bool
) -> None:
    run = sdk.start()
    if sequences:
        sdk.send(run, *[an_event(sequence) for sequence in sequences])
    assert sdk.finish(run, last, dropped_events=dropped).json() == {"trace_complete": complete}


def test_silent_runs_are_shown_as_abandoned(sdk: Sdk, engine: Engine) -> None:
    quiet, active = sdk.start(), sdk.start()
    with engine.begin() as connection:
        long_ago = datetime.now(UTC) - timedelta(hours=1)
        connection.execute(
            update(Run).where(Run.id == uuid.UUID(quiet)).values(last_activity_at=long_ago)
        )
    assert sdk.read(quiet)["status"] == "abandoned"
    assert [run["id"] for run in sdk.list(status="abandoned")["runs"]] == [quiet]
    assert [run["id"] for run in sdk.list(status="running")["runs"]] == [active]


# --- access


def test_keys_only_reach_their_own_project(client: TestClient, sdk: Sdk) -> None:
    eve = new_sdk(client, "eve@example.com")
    run = sdk.start()
    assert eve.send(run, an_event(1)).status_code == 404
    assert eve.finish(run, 0).status_code == 404
    assert eve.register(run).status_code == 409
    url = f"/api/v1/projects/{eve.project}/runs/{run}"
    assert client.get(url, headers=eve.owner).status_code == 404  # right project, wrong run
    assert eve.list()["runs"] == []
    assert sdk.read(run)["events"] == []


def test_ingest_keys_cannot_read_but_manage_keys_can(client: TestClient, sdk: Sdk) -> None:
    run = sdk.start()
    manage = new_key(client, sdk.owner, sdk.project, "manage")
    for url in (
        f"/api/v1/projects/{sdk.project}/runs",
        f"/api/v1/projects/{sdk.project}/runs/{run}",
    ):
        assert client.get(url, headers=sdk.key).status_code == 403
        assert client.get(url, headers=manage).status_code == 200


def test_revoking_a_key_stops_it_immediately_and_rotation_works(
    client: TestClient, sdk: Sdk
) -> None:
    run = sdk.start()
    keys = f"/api/v1/projects/{sdk.project}/api-keys"
    old_id = client.get(keys, headers=sdk.owner).json()[0]["id"]
    new = Sdk(client, new_key(client, sdk.owner, sdk.project), sdk.owner, sdk.project)
    assert new.send(run, an_event(1)).status_code == 200  # both keys work during rotation
    assert sdk.send(run, an_event(2)).status_code == 200
    assert client.delete(f"{keys}/{old_id}", headers=sdk.owner).status_code == 204
    assert sdk.send(run, an_event(3)).status_code == 401
    assert new.send(run, an_event(3)).status_code == 200


def test_sending_traces_needs_an_api_key(client: TestClient, sdk: Sdk) -> None:
    run = sdk.start()
    for headers in ({}, sdk.owner, {"Authorization": "Bearer aro_made-up"}):
        assert Sdk(client, headers, {}, "").send(run, an_event(1)).status_code == 401


# --- listing


def test_pages_cover_every_run_once_even_with_equal_times(sdk: Sdk) -> None:
    created = {sdk.start() for _ in range(5)}
    seen: list[str] = []
    page = sdk.list(limit=2)
    while True:
        seen += [run["id"] for run in page["runs"]]
        if not page["next_cursor"]:
            break
        page = sdk.list(limit=2, cursor=page["next_cursor"])
    assert len(seen) == 5
    assert set(seen) == created


def test_newest_runs_come_first(sdk: Sdk) -> None:
    old = sdk.start()
    new = sdk.start(started_at=(START + timedelta(days=1)).isoformat())
    assert [run["id"] for run in sdk.list()["runs"]] == [new, old]


def test_search_and_filters(sdk: Sdk) -> None:
    percent = sdk.start(task="Reach 100% coverage", task_key="cover")
    other = sdk.start(task="Other", agent_name="Planner")
    assert [r["id"] for r in sdk.list(search="100%")["runs"]] == [percent]
    assert [r["id"] for r in sdk.list(search="planner")["runs"]] == [other]
    assert [r["id"] for r in sdk.list(task_key="cover")["runs"]] == [percent]
    assert sdk.list(search="_")["runs"] == []  # a wildcard in SQL, but not here


@pytest.mark.parametrize("cursor", ["x", "%00", "YWJj", "MjAyNi0wMS0wMXxhYmM=", "é"])
def test_bad_cursor_is_a_client_error(client: TestClient, sdk: Sdk, cursor: str) -> None:
    url = f"/api/v1/projects/{sdk.project}/runs"
    assert client.get(url, params={"cursor": cursor}, headers=sdk.owner).status_code == 422


# --- untrusted content


def test_secrets_never_reach_the_database(sdk: Sdk, engine: Engine) -> None:
    secret = "ghp_" + "a1B2" * 9
    run = sdk.start(task=f"use {secret}", agent_config={"password": "hunter2"}, agent_name=secret)
    sdk.send(
        run,
        an_event(1, name=secret, input={"token": "hunter2"}, output=[secret], error=secret),
    )
    sdk.finish(run, 1, final_response=secret, error="password=hunter2")
    with Session(engine) as db:
        rows = db.execute(select(Run.__table__)).all() + db.execute(select(Event.__table__)).all()
    stored = repr(rows)
    assert "hunter2" not in stored
    assert secret not in stored
    assert stored.count("[REDACTED]") == 9


def test_unusual_json_is_stored_or_rejected_but_never_crashes(sdk: Sdk) -> None:
    run = sdk.start()
    deep = "[" * 5000 + "]" * 5000
    raw = {
        "null character": '"a\\u0000b"',
        "lone surrogate": '"\\ud800"',
        "not a number": "NaN",
        "huge number": "9" * 5000,
        "deep nesting": deep,
        "null key": '{"\\u0000": 1}',
    }
    for number, (name, value) in enumerate(raw.items(), start=1):
        body = json.dumps({"events": [an_event(number, output="HERE")]}).replace('"HERE"', value)
        response = sdk.client.post(f"{RUNS}/{run}/events", content=body, headers=sdk.key)
        assert response.status_code in (200, 400, 422), f"{name}: {response.status_code}"
    sdk.read(run)


@pytest.mark.parametrize(
    "changes",
    [
        {"sequence": 0},
        {"sequence": 5001},
        {"duration_ms": -1},
        {"kind": "other"},
        {"type": "other"},
        {"status": None},
        {"occurred_at": "2026-01-01T00:00:00"},  # no time zone
        {"occurred_at": "0001-01-01T00:00:00+14:00"},
        {"event_id": "not-an-id"},
    ],
    ids=str,
)
def test_invalid_events_are_rejected(sdk: Sdk, changes: dict[str, object]) -> None:
    assert sdk.send(sdk.start(), {**an_event(1), **changes}).status_code == 422


def test_oversized_requests_are_refused(sdk: Sdk) -> None:
    run = sdk.start()
    chunk = b"x" * 100_000
    whole = sdk.client.post(f"{RUNS}/{run}/events", content=chunk * 11, headers=sdk.key)
    streamed = sdk.client.post(  # no Content-Length header
        f"{RUNS}/{run}/events", content=(chunk for _ in range(11)), headers=sdk.key
    )
    assert (whole.status_code, streamed.status_code) == (413, 413)


# --- limits


def test_run_limit_per_project(sdk: Sdk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runs, "MAX_RUNS_PER_PROJECT", 1)
    run = sdk.start()
    assert sdk.register(str(uuid.uuid4())).status_code == 409
    assert sdk.register(run).status_code == 201  # a retry still succeeds


def test_expired_runs_are_deleted_with_their_events(sdk: Sdk, engine: Engine) -> None:
    old = sdk.start()
    sdk.send(old, an_event(1))
    with engine.begin() as connection:
        connection.execute(update(Run).values(expires_at=datetime.now(UTC)))
    new = sdk.start()
    with Session(engine) as db:
        assert [str(run_id) for run_id in db.scalars(select(Run.id))] == [new]
        assert db.scalar(select(func.count()).select_from(Event)) == 0

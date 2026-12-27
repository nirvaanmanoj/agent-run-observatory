"""The real SDK sending to the real API and database over HTTP."""

import socket
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import app.redaction
import pytest
import uvicorn
from agent_run_observatory import Client, _client, _redaction
from conftest import Headers, new_key, new_project, new_user
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send


class Network:
    """Sits in front of the real application and fails on demand."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app
        self.down = False  # refuse everything
        self.lose_replies = 0  # process the request, but report a failure

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if self.down:
            return await self.unavailable(send)
        if self.lose_replies == 0:
            return await self.app(scope, receive, send)
        self.lose_replies -= 1

        async def discard(message: Message) -> None:
            pass

        await self.app(scope, receive, discard)
        return await self.unavailable(send)

    @staticmethod
    async def unavailable(send: Send) -> None:
        await send({"type": "http.response.start", "status": 503, "headers": []})
        await send({"type": "http.response.body", "body": b""})


class Setup:
    def __init__(self, client: TestClient, url: str, network: Network) -> None:
        self.network = network
        self.url = url
        self._client = client
        self._owner: Headers = new_user(client, "ada@example.com")
        self._project = new_project(client, self._owner)
        key = new_key(client, self._owner, self._project)
        self.key = key["Authorization"].removeprefix("Bearer ")

    def call(self, method: str, path: str, body: object = None) -> Any:  # noqa: ANN401
        """Call a route of this project as its owner."""
        url = f"/api/v1/projects/{self._project}{path}"
        response = self._client.request(method, url, json=body, headers=self._owner)
        assert response.status_code == 200, response.text
        return response.json()

    def trace(self, run_id: str) -> dict[str, Any]:
        return self.call("GET", f"/runs/{run_id}")


@pytest.fixture
def setup(client: TestClient, app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> Iterator[Setup]:
    monkeypatch.setattr(_client, "FIRST_RETRY_DELAY", 0.02)
    network = Network(app)
    listener = socket.create_server(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(network, log_level="error", lifespan="off"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    yield Setup(client, f"http://127.0.0.1:{listener.getsockname()[1]}", network)
    server.should_exit = True
    thread.join(5)
    listener.close()


def test_trace_reaches_the_database(setup: Setup) -> None:
    with Client(setup.key, setup.url) as sdk:
        with sdk.run("Fix it", "fixer", task_key="fix", agent_config={"v": 1}) as run:
            with run.step("work"), run.tool("read", {"path": "a", "token": "hunter2"}) as read:
                read.output = {"text": 'quotes " and \\ and é'}
            run.response = "Done"
        assert sdk.flush() is True
    trace = setup.trace(run.id)
    assert (trace["status"], trace["trace_complete"]) == ("succeeded", True)
    assert (trace["task_key"], trace["final_response"]) == ("fix", "Done")
    work, read_start, read_end, _ = trace["events"]
    assert read_start["parent_step_id"] == work["step_id"]
    assert read_end["input"] == {"path": "a", "token": "[REDACTED]"}
    assert read_end["output"] == {"text": 'quotes " and \\ and é'}


def test_lost_replies_do_not_create_duplicates(setup: Setup) -> None:
    """The backend stored the data, but the SDK never heard back and sent it again."""
    with Client(setup.key, setup.url) as sdk:
        setup.network.lose_replies = 2  # registering
        with sdk.run("t", "a") as run:
            for _ in range(3):
                assert sdk.flush()
                setup.network.lose_replies = 2  # sending events
                with run.tool("x"):
                    pass
            assert sdk.flush()
            setup.network.lose_replies = 2  # finishing
        assert sdk.flush() is True
    trace = setup.trace(run.id)
    assert [event["sequence"] for event in trace["events"]] == [1, 2, 3, 4, 5, 6]
    assert trace["trace_complete"] is True


def test_short_outage_loses_nothing(setup: Setup) -> None:
    setup.network.down = True
    with Client(setup.key, setup.url) as sdk:
        with sdk.run("t", "a") as run:
            for _ in range(120):
                with run.tool("x"):
                    pass
            time.sleep(0.1)
            setup.network.down = False
        assert sdk.flush() is True
    trace = setup.trace(run.id)
    assert (len(trace["events"]), trace["trace_complete"]) == (240, True)


def test_long_outage_is_reported_as_an_incomplete_trace(setup: Setup) -> None:
    with Client(setup.key, setup.url, retry_seconds=0.1) as sdk:
        with sdk.run("t", "a") as run:
            with run.tool("before"):
                pass
            assert sdk.flush()
            setup.network.down = True
            with run.tool("during"):
                pass
            assert sdk.flush() is False
            setup.network.down = False
            with run.tool("after"):
                pass
            run.response = "All good!"
        sdk.flush()
    trace = setup.trace(run.id)
    assert [event["sequence"] for event in trace["events"]] == [1, 2, 5, 6]
    assert trace["status"] == "succeeded"  # what the agent claims
    assert trace["trace_complete"] is False  # what we actually know
    assert trace["dropped_events"] == 2


def test_unknown_key_does_not_disturb_the_agent(setup: Setup) -> None:
    with Client(f"aro_{uuid.uuid4()}", setup.url) as sdk, sdk.run("t", "a") as run:
        with run.tool("x") as step:
            step.output = "still works"
    assert step.output == "still works"


def test_extreme_values_are_accepted_by_the_backend(setup: Setup) -> None:
    values: list[object] = [
        "word " * 50_000,
        '"\\' * 50_000,
        "😀" * 50_000,
        list(range(100_000)),
        {"a": {"b": object()}},
        float("inf"),
        10**4000,
        "\x00\ud800",
        None,
    ]
    with Client(setup.key, setup.url) as sdk:
        with sdk.run("😀" * 50_000, "n" * 500, agent_config=values) as run:
            for number, value in enumerate(values):
                with run.tool(f"tool {number} " + "n" * 500, value) as step:
                    step.output = value
                    step.fail(value)
            run.response = "😀" * 50_000
        assert sdk.flush() is True
    assert setup.trace(run.id)["trace_complete"] is True


def test_sdk_and_backend_share_the_same_redaction_rules() -> None:
    ours, theirs = Path(app.redaction.__file__), Path(_redaction.__file__)
    assert ours.read_text("utf-8") == theirs.read_text("utf-8"), f"Copy {ours} to {theirs}"

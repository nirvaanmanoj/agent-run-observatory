"""Getting the trace to the backend when things go wrong."""

import logging
import subprocess
import sys
import threading
import time

import pytest
from agent_run_observatory import Client, Run, _client
from conftest import FakeBackend

# Nothing listens on port 1, so every connection is refused.
OFFLINE = "http://127.0.0.1:1"


def record(run: Run, steps: int) -> None:
    for _ in range(steps):
        with run.tool("t"):
            pass


def record_as_one_batch(client: Client, run: Run, steps: int) -> None:
    """Holding the lock stops the sender from taking the first events before the last exist."""
    with client._lock:
        record(run, steps)


# --- retries


@pytest.mark.parametrize("failure", [500, 503, 429, 408, "lose reply"])
def test_failed_requests_are_retried_without_duplicates(
    client: Client, backend: FakeBackend, failure: int | str
) -> None:
    backend.failures = [failure, failure]  # registering
    with client.run("t", "a") as run:
        record(run, 1)
        client.flush()
        already_sent = len(backend.requests)
        backend.failures = [failure, failure]  # sending events
        record_as_one_batch(client, run, 2)
        client.flush()
        backend.failures = [failure]  # finishing
    assert client.flush() is True
    assert len(backend.trace(run.id)) == 6
    assert backend.is_complete(run.id)
    first, second, third = (body for _, body in backend.requests[already_sent:][:3])
    assert first == second == third  # retries repeat the same event IDs


def test_delays_double_up_to_a_limit(backend: FakeBackend, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_client, "LONGEST_RETRY_DELAY", 0.08)
    monkeypatch.setattr(_client.random, "uniform", lambda low, high: high)
    backend.always = 503
    client = Client("k", backend.url, retry_seconds=0.4)
    waits: list[float] = []
    original = client._lock.wait_for

    def spy(predicate: object, timeout: float | None = None) -> bool:
        if threading.current_thread().name == "aro-sender" and timeout is not None:
            waits.append(timeout)
        return original(predicate, timeout)  # type: ignore[arg-type]

    monkeypatch.setattr(client._lock, "wait_for", spy)
    client.run("t", "a")
    assert client.flush(5) is False
    assert waits[:5] == [0.01, 0.02, 0.04, 0.08, 0.08]
    assert sum(waits) <= 0.4  # and it stops trying
    client.close()


def test_server_can_ask_for_a_longer_wait(backend: FakeBackend) -> None:
    client = Client("k", backend.url)
    backend.failures, backend.retry_after = [429], "1"
    started = time.monotonic()
    client.run("t", "a")
    assert client.flush(5)
    assert time.monotonic() - started >= 1
    client.close()


def test_refused_data_is_not_retried(client: Client, backend: FakeBackend) -> None:
    with client.run("t", "a") as run:
        record_as_one_batch(client, run, 1)
        assert client.flush()
        backend.failures = [422]
        record_as_one_batch(client, run, 1)
        assert client.flush() is False
        record_as_one_batch(client, run, 1)
        assert client.flush()
    client.flush()
    assert len(backend.requests) == 5  # register, 3 batches, finish
    assert backend.finished[run.id]["dropped_events"] == 2
    assert not backend.is_complete(run.id)


def test_a_refused_key_stops_recording_with_one_warning(
    client: Client, backend: FakeBackend, caplog: pytest.LogCaptureFixture
) -> None:
    backend.always = 401
    with client.run("t", "a") as run:
        record(run, 3)
        assert client.flush() is False
        record(run, 3)
    with client.run("t2", "a") as second:
        record(second, 3)
    assert client.flush() is False
    assert len(backend.requests) == 1
    assert [r.message for r in caplog.records] == ["The API key was refused; recording has stopped"]


def test_redirects_are_not_followed(client: Client, backend: FakeBackend) -> None:
    backend.failures = [307]
    client.run("t", "a")
    assert client.flush() is False
    assert len(backend.requests) == 1


# --- backend unavailable


def test_agent_is_unaffected_when_the_backend_is_down() -> None:
    client = Client("k", OFFLINE, retry_seconds=0.1)
    started = time.monotonic()
    with client.run("t", "a") as run:
        record(run, 200)
        answer = 42
    assert answer == 42
    assert time.monotonic() - started < 1  # never waited for the network
    assert client.close(timeout=0.2) is False


def test_backend_returning_in_time_loses_nothing(client: Client, backend: FakeBackend) -> None:
    backend.always = 503
    with client.run("t", "a") as run:
        record(run, 150)
        time.sleep(0.1)
        backend.always = None
    assert client.flush() is True
    assert len(backend.trace(run.id)) == 300
    assert backend.is_complete(run.id)


def test_backend_returning_late_records_the_rest_as_incomplete(backend: FakeBackend) -> None:
    client = Client("k", backend.url, retry_seconds=0.05)
    backend.always = 503
    with client.run("t", "a") as run:
        record(run, 2)
        assert client.flush() is False  # gave up on the first four events
        backend.always = None
        record(run, 1)
    assert client.close() is True
    assert [event["sequence"] for event in backend.trace(run.id)] == [5, 6]
    end = backend.finished[run.id]
    assert (end["last_sequence"], end["dropped_events"]) == (6, 4)
    assert not backend.is_complete(run.id)


# --- limits


def test_full_queue_drops_events_and_says_so(
    backend: FakeBackend, caplog: pytest.LogCaptureFixture
) -> None:
    client = Client("k", backend.url, max_queued_events=10)
    backend.hold.clear()  # the network is stuck
    with client.run("t", "a") as run:
        record(run, 50)
        run.response = "Done"
    assert client._queued_events <= 10
    backend.hold.set()
    assert client.close() is False
    end = backend.finished[run.id]  # finishing does not need space in the queue
    assert (end["last_sequence"], end["final_response"]) == (100, "Done")
    assert end["dropped_events"] == 100 - len(backend.trace(run.id)) >= 80
    assert not backend.is_complete(run.id)
    assert sum("Event limit reached" in r.message for r in caplog.records) == 1


def test_queue_is_limited_by_size_too(
    backend: FakeBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_client, "MAX_QUEUED_BYTES", 50_000)
    client = Client("k", backend.url)
    backend.hold.clear()
    with client.run("t", "a") as run:
        for _ in range(20):
            with run.tool("big", "word " * 3_000):
                pass
    assert client._queued_bytes <= 50_000
    backend.hold.set()
    client.close()
    assert backend.finished[run.id]["dropped_events"] > 0


def test_run_length_limit(
    client: Client, backend: FakeBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_client, "MAX_SEQUENCE", 5)
    with client.run("t", "a") as run:
        record(run, 4)
    client.flush()
    assert [event["sequence"] for event in backend.trace(run.id)] == [1, 2, 3, 4, 5]
    assert backend.finished[run.id]["dropped_events"] == 3


def test_waiting_runs_are_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_client, "MAX_WAITING_RUNS", 3)
    client = Client("k", OFFLINE)
    for _ in range(10):
        with client.run("t", "a") as run:
            record(run, 1)
    assert len(client._runs) == 3
    client.close(timeout=0)


def test_batches_respect_the_backend_limits(client: Client, backend: FakeBackend) -> None:
    backend.hold.clear()
    with client.run("t", "a") as run:
        record(run, 120)
        for _ in range(60):
            with run.tool("big", "é " * 7_900):
                pass
    backend.hold.set()
    assert client.flush()
    batches = [body["events"] for path, body in backend.requests if path.endswith("/events")]
    assert max(map(len, batches)) == 100
    assert max(len(_client._encode({"events": batch})) for batch in batches) < 1_000_000
    assert backend.is_complete(run.id)


# --- flush, close and cleanup


def test_flush_reports_a_timeout_then_success(client: Client, backend: FakeBackend) -> None:
    backend.hold.clear()
    with client.run("t", "a") as run:
        record(run, 1)
    assert client.flush(timeout=0.05) is False
    backend.hold.set()
    assert client.flush() is True
    assert client.flush() is True  # nothing to do


def test_client_context_manager_delivers_everything(backend: FakeBackend) -> None:
    with Client("k", backend.url) as client, client.run("t", "a") as run:
        record(run, 3)
    assert backend.is_complete(run.id)
    assert client._thread is not None
    client._thread.join(2)
    assert not client._thread.is_alive()


def test_client_context_manager_does_not_hide_exceptions(backend: FakeBackend) -> None:
    with pytest.raises(ZeroDivisionError), Client("k", backend.url) as client:
        with client.run("t", "a") as run:
            1 / 0  # noqa: B018
    assert backend.finished[run.id]["error"] == "ZeroDivisionError: division by zero"


def test_close_twice_and_use_after_close_are_harmless(backend: FakeBackend) -> None:
    client = Client("k", backend.url)
    unfinished = client.run("t", "a")
    assert client.close() is True
    assert client.close() is True
    record(unfinished, 1)
    unfinished.end()
    with client.run("later", "a") as run:
        record(run, 1)
    assert run.id not in backend.runs
    assert backend.finished == {}


def test_close_does_not_wait_longer_than_asked(caplog: pytest.LogCaptureFixture) -> None:
    client = Client("k", OFFLINE)
    with client.run("t", "a") as run:
        record(run, 5)
    started = time.monotonic()
    assert client.close(timeout=0.1) is False
    assert time.monotonic() - started < 1
    assert any("could be delivered" in r.message for r in caplog.records)


def test_program_that_forgets_to_close_still_delivers(backend: FakeBackend) -> None:
    script = f"""
from agent_run_observatory import Client
with Client("k", "{backend.url}").run("t", "a") as run:
    with run.tool("x"):
        pass
"""
    subprocess.run([sys.executable, "-c", script], check=True, timeout=30)  # noqa: S603
    (run_id,) = backend.runs
    assert backend.is_complete(run_id)


# --- the SDK's own problems


@pytest.mark.parametrize(
    "settings",
    [
        {},
        {"api_key": "k", "url": "ftp://x"},
        {"api_key": "k", "url": "nonsense"},
        {"api_key": "bad\nkey"},
        {"api_key": "k", "url": "http://[broken"},
    ],
    ids=str,
)
def test_bad_settings_only_disable_recording(settings: dict[str, str]) -> None:
    with Client(**settings) as client, client.run("t", "a") as run:
        record(run, 1)
        result = "agent finished"
    assert result == "agent finished"
    assert client._thread is None


def test_settings_come_from_the_environment(
    backend: FakeBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ARO_API_KEY", "k")
    monkeypatch.setenv("ARO_URL", backend.url)
    with Client() as client, client.run("t", "a") as run:
        pass
    assert run.id in backend.runs


@pytest.mark.parametrize("broken", ["_encode", "datetime", "prepare_text"])
def test_bugs_inside_the_sdk_do_not_reach_the_agent(
    client: Client, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, broken: str
) -> None:
    def bug(*args: object) -> None:
        raise RuntimeError("SDK bug")

    with client.run("t", "a") as run:
        monkeypatch.setattr(_client, broken, bug)
        with run.tool("x") as step:
            step.output = "fine"
        with client.run("t", "a") as second:
            record(second, 1)
    assert step.output == "fine"
    assert any("Tracing problem" in r.message for r in caplog.records)


def test_a_bug_while_sending_does_not_stop_later_runs(
    client: Client, backend: FakeBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = client._transport.post

    def bug(path: str, body: bytes) -> tuple[int, float]:
        raise RuntimeError("SDK bug")

    monkeypatch.setattr(client._transport, "post", bug)
    client.run("t", "a")
    assert client.flush() is False
    monkeypatch.setattr(client._transport, "post", original)
    with client.run("t", "a") as run:
        record(run, 1)
    assert client.flush() is True
    assert backend.is_complete(run.id)


def test_logging_never_contains_the_key(
    backend: FakeBackend, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    backend.always = 401
    with Client("very-private-key", backend.url) as client:
        client.run("t", "a")
    assert "very-private-key" not in caplog.text


def test_a_web_page_is_not_mistaken_for_delivery(backend: FakeBackend) -> None:
    """A host that is waking up may answer 200 with a page of its own."""
    backend.failures = ["web page", "web page"]
    with Client("k", backend.url) as client:
        with client.run("t", "a") as run, run.tool("x"):
            pass
        assert client.flush() is True
    assert backend.is_complete(run.id)

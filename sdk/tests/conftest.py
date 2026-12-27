import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from agent_run_observatory import Client, _client


class FakeBackend:
    """A small HTTP server that follows the real backend's rules and can fail on demand."""

    def __init__(self) -> None:
        self.runs: dict[str, dict[str, Any]] = {}
        self.events: dict[str, dict[str, dict[str, Any]]] = {}  # run ID -> event ID -> event
        self.finished: dict[str, dict[str, Any]] = {}
        self.requests: list[tuple[str, dict[str, Any]]] = []
        self.failures: list[int | str] = []  # used up one per request
        self.always: int | None = None
        self.retry_after: str | None = None
        self.hold = threading.Event()  # requests wait while this is cleared
        self.hold.set()
        backend = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 (name required by http.server)
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                backend.hold.wait(10)
                backend.requests.append((self.path, body))
                failure = backend.failures.pop(0) if backend.failures else backend.always
                if isinstance(failure, int):
                    return self.reply(failure)
                if failure == "web page":
                    return self.reply(200, "text/html")
                backend.store(self.path, body)
                if failure == "lose reply":  # stored, but the SDK never finds out
                    self.connection.close()
                    return None
                return self.reply(200)

            def reply(self, status: int, content_type: str = "application/json") -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                if backend.retry_after:
                    self.send_header("Retry-After", backend.retry_after)
                if status == 307:
                    self.send_header("Location", "http://127.0.0.1:1/stolen")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args: object) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.handle_error = lambda *args: None  # type: ignore[method-assign]
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True).start()

    def store(self, path: str, body: dict[str, Any]) -> None:
        if path == "/api/v1/runs":
            self.runs[body["id"]] = body
            return
        run_id = path.split("/")[4]
        if path.endswith("/events"):
            for event in body["events"]:
                self.events.setdefault(run_id, {}).setdefault(event["event_id"], event)
        else:
            self.finished[run_id] = body

    def trace(self, run_id: str) -> list[dict[str, Any]]:
        return sorted(self.events.get(run_id, {}).values(), key=lambda event: event["sequence"])

    def is_complete(self, run_id: str) -> bool:
        """The real backend's rule for a complete trace."""
        sequences = [event["sequence"] for event in self.trace(run_id)]
        end = self.finished[run_id]
        return end["dropped_events"] == 0 and sequences == list(range(1, end["last_sequence"] + 1))

    def close(self) -> None:
        self.hold.set()
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def backend() -> Iterator[FakeBackend]:
    backend = FakeBackend()
    yield backend
    backend.close()


@pytest.fixture(autouse=True)
def fast_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_client, "FIRST_RETRY_DELAY", 0.01)
    monkeypatch.delenv("ARO_API_KEY", raising=False)
    monkeypatch.delenv("ARO_URL", raising=False)


@pytest.fixture
def client(backend: FakeBackend) -> Iterator[Client]:
    client = Client("aro_test", backend.url)
    yield client
    client.close(timeout=0.2)

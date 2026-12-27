"""The client: a bounded queue in front of one background sender thread.

The agent's thread only adds to the queue. It never waits for the network, and problems inside the
SDK are logged instead of raised.
"""

import atexit
import enum
import functools
import json
import logging
import os
import random
import re
import threading
import time
import uuid
from collections import OrderedDict, deque
from collections.abc import Callable
from datetime import UTC, datetime
from importlib.metadata import version
from types import TracebackType
from typing import Any, ParamSpec, Self, TypeVar
from urllib.parse import urlsplit

from agent_run_observatory._run import Run
from agent_run_observatory._transport import NO_RESPONSE, Transport
from agent_run_observatory._values import prepare_json, prepare_text

logger = logging.getLogger("agent_run_observatory")

DEFAULT_URL = "http://127.0.0.1:8000"
MAX_SEQUENCE = 5_000  # the backend's limit for one run
MAX_BATCH_EVENTS = 100
MAX_BATCH_BYTES = 800_000  # the backend refuses requests over 1,000,000
MAX_QUEUED_BYTES = 20_000_000
MAX_WAITING_RUNS = 100
FIRST_RETRY_DELAY = 0.5
LONGEST_RETRY_DELAY = 30.0
RETRYABLE = {NO_RESPONSE, 408, 425, 429}  # and every 5xx

P = ParamSpec("P")
R = TypeVar("R")


def never_raises(default: R) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Log unexpected SDK errors instead of passing them to the agent."""

    def decorate(function: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(function)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            try:
                return function(*args, **kwargs)
            except Exception:
                logger.warning("Tracing problem in %s", function.__name__, exc_info=True)
                return default

        return wrapper

    return decorate


class Result(enum.Enum):
    SENT = enum.auto()
    REJECTED = enum.auto()  # the backend refused it, so repeating it cannot help
    UNAVAILABLE = enum.auto()  # retries are used up
    UNAUTHORIZED = enum.auto()
    STOPPED = enum.auto()  # close() ran out of time


class RunState:
    """Everything still to be sent for one run. Protected by the client's lock."""

    def __init__(self, run_id: str, registration: bytes) -> None:
        self.id = run_id
        self.registration = registration
        self.registered = False
        self.paused = False  # registering failed; try again when there is something new
        self.events: deque[bytes] = deque()
        self.sequence = 0  # events created, including any that were dropped
        self.dropped = 0
        self.result: dict[str, Any] | None = None  # set when the run ends

    @property
    def has_work(self) -> bool:
        return bool(self.events or self.result or not (self.registered or self.paused))


class Client:
    """Send agent traces to an Agent Run Observatory server.

    Settings that are not given come from ARO_API_KEY and ARO_URL. Without an API key, the agent
    runs normally and nothing is recorded.

    With capture_content=False, traces keep task, step names, order, timing and success, but not
    inputs, outputs, answers, error messages or the agent's configuration.
    """

    def __init__(
        self,
        api_key: str | None = None,
        url: str | None = None,
        *,
        capture_content: bool = True,
        max_queued_events: int = 1_000,
        retry_seconds: float = 120.0,
        request_timeout: float = 10.0,
        close_timeout: float = 10.0,
    ) -> None:
        self._lock = threading.Condition()  # guards everything below
        self._runs: OrderedDict[str, RunState] = OrderedDict()
        self._queued_events = 0
        self._queued_bytes = 0
        self._sending = 0  # items taken from the queue but not yet delivered or given up
        self._lost = 0  # items lost since the last flush
        self._enabled = False
        self._stopping = False
        self._thread: threading.Thread | None = None
        self._close_result: bool | None = None
        self._capture_content = capture_content
        self._max_events = max_queued_events
        self._retry_seconds = retry_seconds
        self._close_timeout = close_timeout
        self._configure(api_key, url, request_timeout)

    @never_raises(None)
    def _configure(self, api_key: str | None, url: str | None, request_timeout: float) -> None:
        api_key = (api_key or os.environ.get("ARO_API_KEY") or "").strip()
        url = (url or os.environ.get("ARO_URL") or DEFAULT_URL).strip()
        parts = urlsplit(url)
        if not api_key:
            logger.warning("No API key (ARO_API_KEY), so this agent is not being recorded")
        elif not re.fullmatch(r"[\x21-\x7e]+", api_key):
            logger.warning("The API key contains invalid characters; nothing will be recorded")
        elif parts.scheme not in ("http", "https") or not parts.hostname:
            logger.warning("The server URL is not valid; nothing will be recorded")
        else:
            if parts.scheme == "http" and parts.hostname not in ("localhost", "127.0.0.1", "::1"):
                logger.warning("The server URL uses http, so the API key is sent unencrypted")
            sdk_version = version("agent-run-observatory")
            self._transport = Transport(url, api_key, request_timeout, sdk_version)
            self._enabled = True
            atexit.register(self.close)  # programs that forget to close still send their traces

    # --- used by the agent

    def run(
        self,
        task: str,
        agent_name: str,
        *,
        task_key: str | None = None,
        agent_config: object = None,
    ) -> Run:
        """Start recording one agent run. Use it as "with client.run(...) as run:"."""
        run = Run(self, str(uuid.uuid4()))
        self._start_run(run.id, task, agent_name, task_key, agent_config)
        return run

    def flush(self, timeout: float | None = 10.0) -> bool:
        """Wait until the queue is empty. True if nothing recorded since the last flush was lost."""
        return self._flush(timeout)

    def close(self, timeout: float | None = None) -> bool:
        """Send what is left, then stop. True if nothing was lost since the last flush.

        Safe to call twice. Runs that have not ended stay unfinished on the server.
        """
        return self._close(timeout)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    # --- used by Run

    @never_raises(None)
    def _start_run(
        self, run_id: str, task: str, agent_name: str, task_key: str | None, agent_config: object
    ) -> None:
        if task_key is not None and not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", str(task_key)):
            logger.warning("Ignoring task_key: use up to 100 letters, digits, dots, - and _")
            task_key = None
        registration = {
            "id": run_id,
            "task": prepare_text(task),
            "task_key": task_key,
            "agent_name": prepare_text(agent_name, 100).strip() or "agent",
            "agent_config": prepare_json(agent_config or {}) if self._capture_content else {},
            "started_at": datetime.now(UTC).isoformat(),
        }
        with self._lock:
            if not self._enabled:
                self._lost += 1
                return
            if len(self._runs) >= MAX_WAITING_RUNS:
                self._lost += 1
                logger.warning("Too many runs are waiting to be sent; not recording this one")
                return
            self._runs[run_id] = RunState(run_id, _encode(registration))
            # Also restarts in a forked process, where threads do not survive.
            if self._thread is None or not self._thread.is_alive():
                thread = threading.Thread(target=self._work, name="aro-sender", daemon=True)
                thread.start()
                self._thread = thread
            self._lock.notify_all()

    @never_raises(None)
    def _add_event(self, run_id: str, event: dict[str, Any]) -> None:
        event = {**self._without_content(event), "event_id": str(uuid.uuid4())}
        event["occurred_at"] = datetime.now(UTC).isoformat()
        encoded = _encode(event)  # outside the lock, because it is the slow part
        with self._lock:
            state = self._runs.get(run_id)
            if state is None or state.result is not None:
                return
            # Number the event even if it is dropped: the gap proves that something is missing.
            state.sequence += 1
            if (
                self._queued_events >= self._max_events
                or self._queued_bytes + len(encoded) > MAX_QUEUED_BYTES
                or state.sequence > MAX_SEQUENCE
            ):
                if not state.dropped:
                    logger.warning("Event limit reached; run %s will be incomplete", run_id)
                state.dropped += 1
                self._lost += 1
                return
            encoded = b'{"sequence":%d,%s' % (state.sequence, encoded[1:])
            state.events.append(encoded)
            state.paused = False
            self._queued_events += 1
            self._queued_bytes += len(encoded)
            self._lock.notify_all()

    @never_raises(None)
    def _end_run(self, run_id: str, result: dict[str, Any]) -> None:
        with self._lock:
            state = self._runs.get(run_id)
            if state is not None and state.result is None:
                result = self._without_content(result)
                state.result = {**result, "finished_at": datetime.now(UTC).isoformat()}
                self._lock.notify_all()

    def _without_content(self, fields: dict[str, Any]) -> dict[str, Any]:
        if self._capture_content:
            return fields
        hidden = {name: None for name in ("input", "output", "final_response") if name in fields}
        if fields.get("error"):
            hidden["error"] = "[not captured]"
        return {**fields, **hidden}

    # --- waiting and stopping

    @never_raises(False)
    def _flush(self, timeout: float | None) -> bool:
        with self._lock:
            empty = self._lock.wait_for(self._is_idle, timeout)
            delivered = empty and self._lost == 0
            if empty:
                self._lost = 0
            return delivered

    def _is_idle(self) -> bool:
        return not self._sending and not any(state.has_work for state in self._runs.values())

    @never_raises(False)
    def _close(self, timeout: float | None) -> bool:
        with self._lock:
            if self._close_result is not None:
                return self._close_result
            self._close_result = False
            self._enabled = False  # no new runs; runs in progress are still flushed below
        delivered = self._flush(self._close_timeout if timeout is None else timeout)
        with self._lock:
            waiting = self._queued_events + self._sending
            waiting += sum(1 for state in self._runs.values() if state.result)
            self._stopping = True
            self._runs.clear()
            self._close_result = delivered
            self._lock.notify_all()
        if waiting:
            logger.warning("Closed before %d trace items could be delivered", waiting)
        atexit.unregister(self.close)
        return delivered

    # --- the background thread

    def _work(self) -> None:
        while True:
            with self._lock:
                self._lock.wait_for(lambda: self._stopping or self._next_run() is not None)
                state = self._next_run()
                if self._stopping or state is None:
                    return
                self._runs.move_to_end(state.id)  # take turns, so one busy run cannot block others
                batch = self._take_batch(state)
                self._sending = len(batch) or 1
            try:
                self._deliver(state, batch)
            except Exception:  # a bug here must not end the thread and silently stop all tracing
                logger.warning("Tracing problem while sending", exc_info=True)
                self._lose(state, len(batch) + 1)
                self._forget(state)
            finally:
                with self._lock:
                    self._sending = 0
                    self._lock.notify_all()

    def _next_run(self) -> RunState | None:
        return next((state for state in self._runs.values() if state.has_work), None)

    def _take_batch(self, state: RunState) -> list[bytes]:
        batch: list[bytes] = []
        size = 0
        while state.events and len(batch) < MAX_BATCH_EVENTS:
            size += len(state.events[0]) + 1
            if batch and size > MAX_BATCH_BYTES:
                break
            batch.append(state.events.popleft())
            self._queued_events -= 1
            self._queued_bytes -= len(batch[-1])
        return batch

    def _deliver(self, state: RunState, batch: list[bytes]) -> None:
        if not state.registered and not self._register(state, batch):
            return
        if batch:
            # The same bytes are sent on every retry, so the backend recognises the event IDs.
            result = self._send(f"/runs/{state.id}/events", b'{"events":[%s]}' % b",".join(batch))
            if result is Result.UNAUTHORIZED:
                return self._disable()
            if result is Result.STOPPED:
                return None
            if result is not Result.SENT:
                self._lose(state, len(batch))
        with self._lock:
            if state.result is None or state.events:
                return None
            # Nothing can be added after the result is set, so these totals are final.
            totals = {"last_sequence": state.sequence, "dropped_events": state.dropped}
            body = _encode({**state.result, **totals})
        result = self._send(f"/runs/{state.id}/finish", body)
        if result is Result.UNAUTHORIZED:
            return self._disable()
        if result is not Result.STOPPED:
            if result is not Result.SENT:
                self._lose(state, 1)
            self._forget(state)
        return None

    def _register(self, state: RunState, batch: list[bytes]) -> bool:
        result = self._send("/runs", state.registration)
        if result is Result.SENT:
            state.registered = True
            return True
        if result is Result.UNAUTHORIZED:
            self._disable()
        elif result is Result.REJECTED:
            self._lose(state, len(batch) + 1)
            self._forget(state)
        elif result is Result.UNAVAILABLE:
            # Keep the run. If the backend returns later, the rest is recorded as incomplete.
            with self._lock:
                self._lose(state, len(batch) + len(state.events))
                self._lost += 1  # the registration itself, so flush() cannot report success
                self._drop_queued(state)
                state.paused = True
                ended = state.result is not None
            if ended:
                self._lose(state, 1)
                self._forget(state)
        return False

    def _send(self, path: str, body: bytes) -> Result:
        """Send one request, retrying temporary failures for a limited time."""
        delay = FIRST_RETRY_DELAY
        give_up_at: float | None = None
        while True:
            status, requested_wait = self._transport.post(path, body)
            if 200 <= status < 300:
                return Result.SENT
            if status == 401:
                return Result.UNAUTHORIZED
            if status not in RETRYABLE and status < 500:
                logger.warning("The server refused trace data (HTTP %d)", status)
                return Result.REJECTED
            now = time.monotonic()
            if give_up_at is None:
                give_up_at = now + self._retry_seconds
            # Random variation stops many agents from retrying at the same moment.
            wait = max(delay * random.uniform(0.5, 1.0), requested_wait)  # noqa: S311
            if now + wait > give_up_at:
                logger.warning("The trace server is unavailable; some trace data was lost")
                return Result.UNAVAILABLE
            with self._lock:
                if self._lock.wait_for(lambda: self._stopping, wait):
                    return Result.STOPPED
            delay = min(delay * 2, LONGEST_RETRY_DELAY)

    def _lose(self, state: RunState, count: int) -> None:
        with self._lock:
            state.dropped += count
            self._lost += count

    def _drop_queued(self, state: RunState) -> None:
        self._queued_events -= len(state.events)
        self._queued_bytes -= sum(map(len, state.events))
        state.events.clear()

    def _forget(self, state: RunState) -> None:
        with self._lock:
            self._lost += len(state.events)
            self._drop_queued(state)
            self._runs.pop(state.id, None)

    def _disable(self) -> None:
        logger.warning("The API key was refused; recording has stopped")
        with self._lock:
            self._enabled = False
            self._lost += self._sending
            for state in list(self._runs.values()):
                self._forget(state)


def _encode(value: dict[str, Any]) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()

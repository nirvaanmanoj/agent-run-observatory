"""What the agent touches: runs, steps and the @tool decorator."""

import contextvars
import functools
import inspect
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from types import TracebackType
from typing import TYPE_CHECKING, Any, Literal, ParamSpec, Self, TypeVar

from agent_run_observatory._values import describe_error, prepare_json, prepare_text

if TYPE_CHECKING:
    from agent_run_observatory._client import Client

P = ParamSpec("P")
R = TypeVar("R")

# The run and step the current code is inside. Each thread and asyncio task has its own value.
_current: contextvars.ContextVar[tuple["Run", str | None] | None] = contextvars.ContextVar(
    "agent_run_observatory", default=None
)


class Run:
    """One agent execution.

    Leaving the "with" block normally reports success; an exception reports failure and is raised
    again. This is only the agent's claim. The backend decides separately whether it is supported.
    """

    def __init__(self, client: "Client", run_id: str) -> None:
        self.id = run_id
        self.response: object = None  # the agent's final answer
        self._client = client
        self._failure: str | None = None
        self._started = time.perf_counter()
        self._token: contextvars.Token[Any] | None = None

    def step(self, name: str, input: object = None) -> "Step":  # noqa: A002
        """A group of work, such as "plan" or "fix". Steps started inside become its children."""
        return Step(self, "step", name, input)

    def tool(self, name: str, input: object = None) -> "Step":  # noqa: A002
        return Step(self, "tool", name, input)

    def model(self, name: str, input: object = None) -> "Step":  # noqa: A002
        return Step(self, "model", name, input)

    def fail(self, reason: object) -> None:
        """Report that the agent did not achieve its task, without raising an exception."""
        self._failure = prepare_text(reason) or "failed"

    def end(self) -> None:
        """Finish the run. Only needed without a "with" block. Later steps are ignored."""
        self._client._end_run(
            self.id,
            {
                "status": "succeeded" if self._failure is None else "failed",
                "final_response": None if self.response is None else prepare_text(self.response),
                "error": self._failure,
                "duration_ms": (time.perf_counter() - self._started) * 1000,
            },
        )

    def __enter__(self) -> Self:
        self._token = _current.set((self, None))
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        _restore(self._token, None)
        if exc is not None:
            self._failure = describe_error(exc)
        self.end()


class Step:
    """One operation inside a run. Set "output" before leaving the "with" block."""

    def __init__(
        self,
        run: Run,
        kind: Literal["step", "tool", "model"],
        name: str,
        input: object,  # noqa: A002
    ) -> None:
        self.output: object = None
        self._run = run
        self._failure: str | None = None
        self._input = input
        self._kind = kind
        self._name = name
        self._started = 0.0
        self._fields: dict[str, Any] = {}
        self._outer: tuple[Run, str | None] | None = None
        self._token: contextvars.Token[Any] | None = None

    def fail(self, reason: object) -> None:
        """Mark the step as failed without raising, for example when a command exits with 1."""
        self._failure = prepare_text(reason) or "failed"

    def __enter__(self) -> Self:
        self._outer = _current.get()
        inside_this_run = self._outer is not None and self._outer[0] is self._run
        step_id = str(uuid.uuid4())
        self._fields = {
            "step_id": step_id,
            "parent_step_id": self._outer[1] if self._outer and inside_this_run else None,
            "kind": self._kind,
            "name": prepare_text(self._name, 200) or "unnamed",
            "input": prepare_json(self._input),
        }
        self._token = _current.set((self._run, step_id))
        self._run._client._add_event(self._run.id, {"type": "step_started", **self._fields})
        self._started = time.perf_counter()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        duration_ms = (time.perf_counter() - self._started) * 1000
        _restore(self._token, self._outer)
        if exc is not None:
            self._failure = describe_error(exc)
        self._run._client._add_event(
            self._run.id,
            {
                "type": "step_finished",
                **self._fields,
                "status": "ok" if self._failure is None else "error",
                "output": prepare_json(self.output),
                "error": self._failure,
                "duration_ms": duration_ms,
            },
        )


def _restore(token: contextvars.Token[Any] | None, previous: tuple[Run, str | None] | None) -> None:
    try:
        if token is not None:
            _current.reset(token)
    except (ValueError, RuntimeError):  # left in another context, or entered more than once
        _current.set(previous)


def tool(function: Callable[P, R]) -> Callable[P, R]:
    """Record every call to a function as a tool call of the current run.

    Outside a run, the function behaves as if it were not decorated. Works with async functions.
    """
    name = getattr(function, "__name__", "tool")

    @contextmanager
    def record(args: tuple[Any, ...], kwargs: dict[str, Any]) -> Iterator["Step | None"]:
        current = _current.get()
        if current is None:
            yield None
            return
        with current[0].tool(name, _named_arguments(function, args, kwargs)) as step:
            yield step

    if inspect.iscoroutinefunction(function):

        @functools.wraps(function)
        async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> Any:  # noqa: ANN401
            with record(args, kwargs) as step:
                result = await function(*args, **kwargs)
                if step is not None:
                    step.output = result
                return result

        return async_wrapper  # type: ignore[return-value]

    @functools.wraps(function)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        with record(args, kwargs) as step:
            result = function(*args, **kwargs)
            if step is not None:
                step.output = result
            return result

    return wrapper


def _named_arguments(
    function: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]
) -> dict[str, Any]:
    """Use parameter names, so that an argument called "password" is recognised and removed."""
    try:
        arguments = dict(inspect.signature(function).bind(*args, **kwargs).arguments)
        arguments.pop("self", None)  # the object a method belongs to is not an input
        return arguments
    except (TypeError, ValueError):  # a wrong call: let the function itself report it
        return {"args": args, **kwargs}

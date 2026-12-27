"""A run as the rules see it: finished steps in order, and what is known to be missing."""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property
from typing import Any, Protocol
from uuid import UUID

from app.redaction import REDACTED

# Text that the SDK or backend leaves where it removed something.
_PLACEHOLDERS = (
    REDACTED,
    "[truncated]",
    "[not captured]",
    "[too many items]",
    "[nested too deeply]",
)


def is_partial(value: Any) -> bool:  # noqa: ANN401 (any JSON value)
    """True if part of this value was hidden or shortened, so it is not what the tool saw."""
    if isinstance(value, dict):
        return value.get("_truncated") is True or is_partial(value.get("..."))
    if isinstance(value, list):
        return any(isinstance(item, str) and is_partial(item) for item in value)
    return isinstance(value, str) and any(mark in value for mark in _PLACEHOLDERS)


class EventLike(Protocol):
    event_id: UUID
    sequence: int
    type: str
    step_id: UUID
    kind: str
    name: str
    input: Any
    output: Any
    status: str | None
    error: str | None


@dataclass(frozen=True)
class EventRef:
    """Points a finding to the event that supports it."""

    event_id: UUID
    sequence: int


@dataclass(frozen=True)
class Step:
    kind: str
    name: str
    input: Any
    output: Any
    status: str | None  # None if it never finished
    error: str | None
    start: EventRef | None  # None if the start event was lost
    end: EventRef | None

    @property
    def refs(self) -> tuple[EventRef, ...]:
        return tuple(ref for ref in (self.start, self.end) if ref)

    @property
    def first(self) -> int:
        return self.refs[0].sequence

    @property
    def last(self) -> int:
        return self.refs[-1].sequence

    @cached_property
    def signature(self) -> str:
        """Equal for two calls only if we can see that tool, input and result are the same."""
        content = json.dumps([self.input, self.output, self.error], sort_keys=True)
        nothing_recorded = self.input is None and self.output is None and self.error is None
        if nothing_recorded or '"_truncated": true' in content or is_partial(content):
            return f"unknown call at event {self.first}"
        return json.dumps([self.name, self.status, content])


@dataclass(frozen=True)
class Trace:
    reported_status: str  # "succeeded", "failed", or "running" if no result was ever reported
    duration_ms: float | None
    complete: bool
    dropped_events: int
    steps: tuple[Step, ...]  # ordered by first event
    events: tuple[EventRef, ...]  # ordered by sequence
    missing: tuple[tuple[int, int], ...]  # known gaps, as (first, last) sequence numbers

    @property
    def tools(self) -> list[Step]:
        return [step for step in self.steps if step.kind == "tool"]

    def may_be_missing_after(self, sequence: int) -> bool:
        """Could something have happened after this event that we never received?"""
        if self.complete:
            return False
        if self.reported_status == "running" or not self.missing:
            return True  # incomplete, but we cannot tell where
        return self.missing[-1][1] > sequence

    def may_be_missing_between(self, first: int, last: int) -> bool:
        return any(start < last and end > first for start, end in self.missing)


def build_trace(
    events: Iterable[EventLike],
    *,
    reported_status: str,
    duration_ms: float | None = None,
    complete: bool | None = None,
    last_sequence: int | None = None,
    dropped_events: int | None = None,
) -> Trace:
    ordered = sorted(events, key=lambda event: event.sequence)
    refs = tuple(EventRef(event.event_id, event.sequence) for event in ordered)
    grouped: dict[UUID, dict[str, EventLike]] = {}
    for event in ordered:
        grouped.setdefault(event.step_id, {}).setdefault(event.type, event)

    steps = []
    for pair in grouped.values():
        start, end = pair.get("step_started"), pair.get("step_finished")
        either = end or start
        if either is None:
            continue
        steps.append(
            Step(
                kind=either.kind,
                name=either.name,
                input=either.input,
                output=end.output if end else None,
                status=end.status if end else None,
                error=end.error if end else None,
                start=EventRef(start.event_id, start.sequence) if start else None,
                end=EventRef(end.event_id, end.sequence) if end else None,
            )
        )

    missing = []
    expected = 1
    for ref in refs:
        if ref.sequence > expected:
            missing.append((expected, ref.sequence - 1))
        expected = ref.sequence + 1
    if last_sequence is not None and last_sequence >= expected:
        missing.append((expected, last_sequence))

    return Trace(
        reported_status=reported_status,
        duration_ms=duration_ms,
        complete=bool(complete) and not missing and reported_status != "running",
        dropped_events=dropped_events or 0,
        steps=tuple(steps),  # dictionaries keep insertion order, which is sequence order here
        events=refs,
        missing=tuple(missing),
    )

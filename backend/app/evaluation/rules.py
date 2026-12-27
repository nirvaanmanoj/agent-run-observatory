"""One function per kind of problem.

To add a rule, write a function with the same shape and add it to RULES. A rule never decides the
verdict. It states the effect of what it found, and the engine combines the effects.
"""

import enum
import json
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.evaluation.criteria import Check, Criteria, Evidence
from app.evaluation.trace import EventRef, Step, Trace, is_partial

LONGEST_CYCLE = 10
MAX_REFS = 50


class Effect(enum.StrEnum):
    NONE = "none"  # worth knowing, but says nothing about whether the task succeeded
    CONTRADICTS = "contradicts"  # recorded evidence shows the task was not achieved
    UNPROVEN = "unproven"  # the trace is complete and the proof is not in it
    UNKNOWN = "unknown"  # the proof may exist, but we did not receive it or cannot read it
    TOO_SLOW = "too_slow"  # the run broke its time limit


class Severity(enum.StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: Severity
    effect: Effect
    message: str
    events: tuple[EventRef, ...] = ()


Rule = Callable[[Trace, Criteria], list[Finding]]


def times(count: int) -> str:
    return "once" if count == 1 else f"{count} times"


def shorten(text: str, limit: int = 200) -> str:
    return text if len(text) <= limit else text[:limit] + "..."


def as_json(value: Any) -> str:  # noqa: ANN401 (any JSON value)
    return shorten(json.dumps(value, ensure_ascii=False))


def refs(steps: list[Step]) -> tuple[EventRef, ...]:
    return tuple(ref for step in steps for ref in step.refs)[:MAX_REFS]


def not_proven(trace: Trace, rule: str, message: str, events: tuple[EventRef, ...]) -> Finding:
    """Something is absent. That only counts against the agent if we received every event."""
    if trace.complete:
        return Finding(rule, Severity.ERROR, Effect.UNPROVEN, message, events)
    message += " Part of the trace is missing, so it may have happened without being recorded."
    return Finding(rule, Severity.WARNING, Effect.UNKNOWN, message, events)


# --- is the trace whole?


def incomplete_trace(trace: Trace, criteria: Criteria) -> list[Finding]:
    if trace.complete:
        return []
    reasons = []
    if trace.reported_status == "running":
        reasons.append("the run stopped sending events and never reported a result")
    if trace.missing:
        gaps = [str(a) if a == b else f"{a}-{b}" for a, b in trace.missing[:10]]
        more = f" and {len(trace.missing) - 10} more gaps" if len(trace.missing) > 10 else ""
        reasons.append(f"these event numbers were never received: {', '.join(gaps)}{more}")
    if trace.dropped_events:
        reasons.append(f"the SDK reported {trace.dropped_events} undelivered events")
    message = "The trace is incomplete: " + "; ".join(reasons or ["the event totals disagree"])
    message += ". Lost data is not evidence against the agent, but success cannot be verified."
    # Point to the events on each side of every gap, or to where the trace stops.
    edges = {n for a, b in trace.missing for n in (a - 1, b + 1)}
    if trace.reported_status == "running" and trace.events:
        edges.add(trace.events[-1].sequence)
    beside = tuple(ref for ref in trace.events if ref.sequence in edges)[:MAX_REFS]
    return [
        Finding("incomplete_trace", Severity.WARNING, Effect.UNKNOWN, message, beside),
    ]


# --- did the work happen, and does anything prove it?


def missing_steps(trace: Trace, criteria: Criteria) -> list[Finding]:
    findings = []
    first_success: list[tuple[str, Step]] = []
    for expected in criteria.expected_steps:
        attempts = [step for step in trace.steps if step.name == expected.name]
        succeeded = [step for step in attempts if step.status == "ok"]
        if succeeded:
            first_success.append((expected.name, succeeded[0]))
        if len(succeeded) >= expected.min_count:
            continue
        if attempts:
            message = (
                f"Expected step '{expected.name}' succeeded {len(succeeded)} of the required"
                f" {expected.min_count} times, in {len(attempts)} attempts."
            )
            events = refs(attempts)
        else:
            message = f"Expected step '{expected.name}' never ran."
            events = trace.events[-1:]
            if events:
                message += f" The trace ends at event {events[0].sequence} without it."
        findings.append(not_proven(trace, "missing_step", message, events))

    if criteria.in_order and not findings:
        for (earlier, first), (later, second) in zip(
            first_success, first_success[1:], strict=False
        ):
            if second.first < first.last:
                message = (
                    f"'{later}' first succeeded at event {second.last}, before '{earlier}' first"
                    f" succeeded at event {first.last}, but it is expected after it."
                )
                findings.append(not_proven(trace, "wrong_order", message, refs([second, first])))
    return findings


class Answer(enum.Enum):
    YES = enum.auto()
    NO = enum.auto()
    NOT_THERE = enum.auto()  # the output does not contain the value we need
    UNREADABLE = enum.auto()  # the value was hidden, shortened or not captured


def apply_check(check: Check, output: Any) -> tuple[Answer, Any]:  # noqa: ANN401
    """Return the answer and the value that was examined."""
    if output is None:
        return Answer.UNREADABLE, None
    value = output
    for part in check.path.split(".") if check.path else []:
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdecimal() and int(part) < len(value):
            value = value[int(part)]
        else:
            return (Answer.UNREADABLE if is_partial(value) else Answer.NOT_THERE), None

    if check.contains is not None and isinstance(value, str | list) and check.contains in value:
        return Answer.YES, value  # what we need is visible, even if the rest is not
    if is_partial(value):
        return Answer.UNREADABLE, value
    if value is None:
        return Answer.NOT_THERE, None
    if check.contains is not None:
        return (Answer.NO if isinstance(value, str | list) else Answer.NOT_THERE), value
    if check.equals is not None and not isinstance(value, dict | list):
        # In Python True == 1, but a tool that returns 1 has not returned true.
        same_kind = isinstance(value, bool) == isinstance(check.equals, bool)
        return (Answer.YES if same_kind and value == check.equals else Answer.NO), value
    if check.equals is not None or isinstance(value, bool) or not isinstance(value, int | float):
        return Answer.NOT_THERE, value
    if check.at_least is not None:
        return (Answer.YES if value >= check.at_least else Answer.NO), value
    assert check.at_most is not None  # noqa: S101 (guaranteed by Check)
    return (Answer.YES if value <= check.at_most else Answer.NO), value


def describe_check(check: Check) -> str:
    where = f"'{check.path}'" if check.path else "the output"
    if check.equals is not None:
        return f"{where} to equal {as_json(check.equals)}"
    if check.contains is not None:
        return f"{where} to contain {as_json(check.contains)}"
    if check.at_least is not None:
        return f"{where} to be at least {check.at_least}"
    return f"{where} to be at most {check.at_most}"


def missing_evidence(trace: Trace, criteria: Criteria) -> list[Finding]:
    results = (_examine(trace, evidence) for evidence in criteria.evidence)
    return [finding for finding in results if finding]


def _examine(trace: Trace, evidence: Evidence) -> Finding | None:
    claim = f'No proof that "{evidence.description}":'
    candidates = [step for step in trace.steps if step.name == evidence.step and step.end]
    boundary = None
    if evidence.after:
        boundary = max(
            (step for step in trace.steps if step.name == evidence.after),
            # One that never finished may still be changing things, so it counts as the last.
            key=lambda step: (step.end is None, step.last),
            default=None,
        )
    usable = [step for step in candidates if boundary is None or step.first > boundary.last]
    if boundary and boundary.end is None:
        message = (
            f"{claim} the last '{evidence.after}' started at event {boundary.last} and never"
            " finished, so nothing can show the state after it."
        )
        return not_proven(trace, "missing_evidence", message, boundary.refs)
    if not usable and boundary and candidates:
        latest = max(candidates, key=lambda step: step.last)
        message = (
            f"{claim} '{evidence.step}' last ran at event {latest.last}, which is not after the"
            f" last '{evidence.after}' (event {boundary.last}). It says nothing about the final"
            " result."
        )
        events = refs(sorted([latest, boundary], key=lambda step: step.first))
        return not_proven(trace, "missing_evidence", message, events)
    if not usable:
        started = any(step.name == evidence.step for step in trace.steps)
        message = f"{claim} '{evidence.step}' never {'finished' if started else 'ran'}."
        return not_proven(trace, "missing_evidence", message, trace.events[-1:])

    step = max(usable, key=lambda step: step.last)
    if step.status == "error":
        problem = f"'{evidence.step}' failed at event {step.last}"
        if step.error:
            problem += f" with: {shorten(step.error)}"
        return _contradiction(trace, evidence, step, problem)
    if evidence.check is None:
        return None
    answer, value = apply_check(evidence.check, step.output)
    wanted = describe_check(evidence.check)
    if answer is Answer.YES:
        return None
    if answer is Answer.NO:
        problem = (
            f"'{evidence.step}' at event {step.last} needed {wanted}, but it was {as_json(value)}"
        )
        return _contradiction(trace, evidence, step, problem)
    if answer is Answer.UNREADABLE:
        message = (
            f"{claim} the output of '{evidence.step}' at event {step.last} was not captured, or"
            f" was redacted or shortened, so we cannot check for {wanted}."
        )
        return Finding("missing_evidence", Severity.WARNING, Effect.UNKNOWN, message, step.refs)
    message = (
        f"{claim} '{evidence.step}' at event {step.last} needed {wanted}, but its output has no"
        " such value. If this is unexpected, check the path in the criteria."
    )
    return not_proven(trace, "missing_evidence", message, step.refs)


def _contradiction(trace: Trace, evidence: Evidence, step: Step, problem: str) -> Finding:
    if trace.may_be_missing_after(step.last):
        message = (
            f'The last recorded evidence for "{evidence.description}" is negative: {problem}.'
            " Later events are missing, so the agent may have corrected this without it being"
            " recorded."
        )
        return Finding(
            "contradicting_evidence", Severity.WARNING, Effect.UNKNOWN, message, step.refs
        )
    message = f'The trace contradicts "{evidence.description}": {problem}.'
    return Finding("contradicting_evidence", Severity.ERROR, Effect.CONTRADICTS, message, step.refs)


def too_slow(trace: Trace, criteria: Criteria) -> list[Finding]:
    limit, actual = criteria.max_duration_ms, trace.duration_ms
    if limit is None or actual is None or actual <= limit:
        return []
    message = f"The run took {actual / 1000:.1f} s. The limit is {limit / 1000:.1f} s."
    events = trace.events[:1] + trace.events[1:][-1:]
    return [Finding("too_slow", Severity.ERROR, Effect.TOO_SLOW, message, events)]


# --- how well did the agent work? These do not affect the verdict.


def tool_failures(trace: Trace, criteria: Criteria) -> list[Finding]:
    by_name: dict[str, list[Step]] = defaultdict(list)
    for step in trace.tools:
        by_name[step.name].append(step)
    findings = []
    for name, calls in by_name.items():
        failed = [step for step in calls if step.status == "error"]
        if failed:
            recovered = calls[-1].status == "ok"
            message = (
                f"Tool '{name}' failed {times(len(failed))} in {len(calls)} calls."
                f" First error: {shorten(failed[0].error or 'unknown')}."
                + (" Its last call succeeded." if recovered else " Its last call did not succeed.")
            )
            severity = Severity.INFO if recovered else Severity.WARNING
            findings.append(Finding("tool_failure", severity, Effect.NONE, message, refs(failed)))
        # With events missing, the finish event may simply be lost.
        stuck = [s for s in calls if s.end is None and not trace.may_be_missing_after(s.last)]
        if stuck:
            message = f"Tool '{name}' started {times(len(stuck))} without ever finishing."
            findings.append(
                Finding("tool_failure", Severity.WARNING, Effect.NONE, message, refs(stuck))
            )
    return findings


def _unbroken_groups(trace: Trace, criteria: Criteria) -> list[list[Step]]:
    """Split tool calls wherever events are missing, because other calls may belong there."""
    groups: list[list[Step]] = [[]]
    for step in trace.tools:
        if step.name in criteria.may_repeat:
            continue
        if groups[-1] and trace.may_be_missing_between(groups[-1][-1].first, step.last):
            groups.append([])
        groups[-1].append(step)
    return groups


def repeated_calls(trace: Trace, criteria: Criteria) -> list[Finding]:
    """The same tool, input and result again and again, with no reason to expect a new result."""
    changing = set(criteria.state_changing_tools)
    repeats: dict[str, list[Step]] = {}
    findings = []

    def report() -> None:
        for calls in repeats.values():
            if len(calls) > criteria.max_identical_calls:
                message = (
                    f"Tool '{calls[0].name}' was called {len(calls)} times with the same input and"
                    f" the same result. At most {criteria.max_identical_calls} are allowed."
                )
                findings.append(
                    Finding("repeated_calls", Severity.WARNING, Effect.NONE, message, refs(calls))
                )
        repeats.clear()

    for group in _unbroken_groups(trace, criteria):
        for step in group:
            # Without a list of tools that change things, any different call might have.
            if step.name in changing if changing else step.signature not in repeats:
                report()
            repeats.setdefault(step.signature, []).append(step)
        report()
    return findings


def loops(trace: Trace, criteria: Criteria) -> list[Finding]:
    """A cycle of several calls, such as search, read, search, read, that makes no progress."""
    findings = []
    for group in _unbroken_groups(trace, criteria):
        keys = [step.signature for step in group]
        position = 0
        while position < len(keys):
            length, cycles = _longest_cycle(keys, position)
            if cycles > criteria.max_loop_cycles:
                calls = group[position : position + length * cycles]
                names = " -> ".join(step.name for step in calls[:length])
                message = (
                    f"The agent repeated the same cycle {cycles} times with the same results:"
                    f" {names}. At most {criteria.max_loop_cycles} are allowed."
                )
                findings.append(
                    Finding("loop", Severity.WARNING, Effect.NONE, message, refs(calls))
                )
                position += length * cycles
            else:
                position += 1
    return findings


def _longest_cycle(keys: list[str], start: int) -> tuple[int, int]:
    """Return (cycle length, number of cycles) for the shortest cycle that repeats most."""
    best = (1, 1)
    for length in range(2, LONGEST_CYCLE + 1):
        cycle = keys[start : start + length]
        if len(set(cycle)) == 1:  # one repeated call, which is the other rule's job
            continue
        cycles = 1
        while keys[start + cycles * length : start + (cycles + 1) * length] == cycle:
            cycles += 1
        if cycles > best[1]:
            best = (length, cycles)
    return best


def too_many_calls(trace: Trace, criteria: Criteria) -> list[Finding]:
    """Catches loops whose input or result changes slightly every time."""
    calls = trace.tools
    if len(calls) <= criteria.max_tool_calls:
        return []
    message = (
        f"The agent made {len(calls)} tool calls. At most {criteria.max_tool_calls} are allowed."
    )
    events = calls[criteria.max_tool_calls].refs  # the first call over the limit
    return [Finding("too_many_calls", Severity.WARNING, Effect.NONE, message, events)]


RULES: tuple[Rule, ...] = (
    incomplete_trace,
    missing_evidence,
    missing_steps,
    too_slow,
    tool_failures,
    repeated_calls,
    loops,
    too_many_calls,
)

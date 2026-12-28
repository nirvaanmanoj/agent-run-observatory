"""The evaluation engine alone: no database, no network."""

import itertools
import random
import uuid
from dataclasses import dataclass, replace
from typing import Any

import pytest
from app.evaluation.criteria import Check, Criteria
from app.evaluation.engine import MAX_FINDINGS, Evaluation, Verdict, evaluate
from app.evaluation.rules import RULES, Answer, Effect, Finding, Severity, apply_check
from app.evaluation.trace import Trace, build_trace
from pydantic import ValidationError


@dataclass(frozen=True)
class FakeEvent:
    event_id: uuid.UUID
    sequence: int
    type: str
    step_id: uuid.UUID
    kind: str
    name: str
    input: Any = None
    output: Any = None
    status: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class Call:
    """One tool call, which becomes a start event and a finish event."""

    name: str
    input: Any = None
    output: Any = None
    error: str | None = None
    kind: str = "tool"
    finished: bool = True


def events_for(*calls: Call) -> list[FakeEvent]:
    events: list[FakeEvent] = []
    for call in calls:
        step, kind = uuid.uuid4(), call.kind
        start = FakeEvent(
            uuid.uuid4(), len(events) + 1, "step_started", step, kind, call.name, call.input
        )
        events.append(start)
        if call.finished:
            events.append(
                replace(
                    start,
                    event_id=uuid.uuid4(),
                    sequence=len(events) + 1,
                    type="step_finished",
                    output=call.output,
                    status="error" if call.error else "ok",
                    error=call.error,
                )
            )
    return events


def trace_of(events: list[FakeEvent], claim: str = "succeeded", last: int | None = None) -> Trace:
    """Lost events are the ones missing from the list, as in a real run."""
    last = max((e.sequence for e in events), default=0) if last is None else last
    return build_trace(
        events,
        reported_status=claim,
        duration_ms=1_000,
        complete=None if claim == "running" else len(events) == last,
        last_sequence=None if claim == "running" else last,
        dropped_events=None if claim == "running" else last - len(events),
    )


def judge(*calls: Call, claim: str = "succeeded", **criteria: Any) -> Evaluation:  # noqa: ANN401
    return evaluate(trace_of(events_for(*calls), claim), Criteria(**criteria))


def rules(evaluation: Evaluation) -> list[str]:
    return [finding.rule for finding in evaluation.findings]


def the(evaluation: Evaluation, rule: str) -> Finding:
    [finding] = [finding for finding in evaluation.findings if finding.rule == rule]
    return finding


def numbers(finding: Finding) -> list[int]:
    return [ref.sequence for ref in finding.events]


SEARCH = Call("search", {"pattern": "bug"}, ["a.py:1"])
EDIT = Call("write_file", {"path": "a.py"}, "ok")
PASS = Call("run_tests", {}, {"passed": True})
FAIL = Call("run_tests", {}, {"passed": False})
TESTS_PASS = {
    "description": "Tests pass after the last edit",
    "step": "run_tests",
    "after": "write_file",
    "check": {"path": "passed", "equals": True},
}
PROOF = {"evidence": [TESTS_PASS]}


# --- verdicts


def test_proven_success_is_verified() -> None:
    result = judge(SEARCH, FAIL, EDIT, PASS, **PROOF)
    assert (result.verdict, result.findings) == (Verdict.VERIFIED, ())


def test_claim_contradicted_by_the_last_result_is_unsupported() -> None:
    result = judge(EDIT, PASS, EDIT, FAIL, **PROOF)
    assert result.verdict is Verdict.UNSUPPORTED
    assert rules(result) == ["unsupported_claim", "contradicting_evidence"]
    assert numbers(the(result, "contradicting_evidence")) == [7, 8]
    assert numbers(the(result, "unsupported_claim")) == [7, 8]
    assert "needed 'passed' to equal true, but it was false" in result.findings[1].message


def test_reported_failure_stays_failed_even_if_the_evidence_is_good() -> None:
    result = judge(EDIT, PASS, claim="failed", **PROOF)
    assert result.verdict is Verdict.FAILED
    assert rules(result) == ["unexpected_failure_report"]
    assert "unexpected_failure_report" not in rules(judge(EDIT, FAIL, claim="failed", **PROOF))
    assert rules(judge(EDIT, PASS, claim="failed")) == []  # nothing says what proof would be


def test_run_that_never_reported_is_unverified_not_failed() -> None:
    result = judge(EDIT, FAIL, claim="running", **PROOF)
    assert result.verdict is Verdict.UNVERIFIED
    assert "never reported a result" in result.reason
    assert "never reported a result" in the(result, "incomplete_trace").message


def test_without_criteria_success_is_unverified() -> None:
    trace = trace_of(events_for(EDIT, PASS))
    assert evaluate(trace, None).verdict is Verdict.UNVERIFIED
    assert evaluate(trace, Criteria(max_tool_calls=5)).verdict is Verdict.UNVERIFIED


def test_time_limit() -> None:
    result = judge(EDIT, PASS, max_duration_ms=999, **PROOF)
    assert (result.verdict, rules(result)) == (Verdict.FAILED, ["too_slow"])
    assert judge(EDIT, PASS, max_duration_ms=1_000, **PROOF).verdict is Verdict.VERIFIED


# --- evidence


def test_a_test_from_before_the_last_edit_proves_nothing() -> None:
    result = judge(EDIT, PASS, EDIT, **PROOF)
    assert result.verdict is Verdict.UNSUPPORTED
    finding = the(result, "missing_evidence")
    assert numbers(finding) == [3, 4, 5, 6]
    assert "last ran at event 4" in finding.message


def test_tests_that_never_ran() -> None:
    result = judge(SEARCH, EDIT, **PROOF)
    assert result.verdict is Verdict.UNSUPPORTED
    assert "'run_tests' never ran" in the(result, "missing_evidence").message
    result = judge(EDIT, replace(PASS, finished=False), **PROOF)
    assert "'run_tests' never finished" in the(result, "missing_evidence").message


def test_crashing_tests_are_evidence_against_success() -> None:
    result = judge(EDIT, replace(PASS, output=None, error="TimeoutExpired"), **PROOF)
    assert "TimeoutExpired" in the(result, "contradicting_evidence").message


def test_edit_that_never_finished_cannot_be_proven() -> None:
    result = judge(replace(EDIT, finished=False), EDIT, PASS, **PROOF)
    assert result.verdict is Verdict.UNSUPPORTED
    assert numbers(the(result, "missing_evidence")) == [1]


@pytest.mark.parametrize(
    "output", [None, "[REDACTED]", {"_truncated": True, "preview": "{"}, {"passed": "[REDACTED]"}]
)
def test_unreadable_evidence_is_unknown_not_missing(output: object) -> None:
    result = judge(EDIT, replace(PASS, output=output), **PROOF)
    assert result.verdict is Verdict.UNVERIFIED
    assert the(result, "missing_evidence").effect is Effect.UNKNOWN


def test_evidence_without_a_check_only_needs_to_finish() -> None:
    evidence = [{"description": "Deployed", "step": "deploy"}]
    assert judge(Call("deploy"), evidence=evidence).verdict is Verdict.VERIFIED
    broken = Call("deploy", error="refused")
    assert judge(broken, evidence=evidence).verdict is Verdict.UNSUPPORTED


@pytest.mark.parametrize(
    ("check", "output", "answer"),
    [
        ({"equals": "ok"}, "ok", Answer.YES),
        ({"equals": 1}, True, Answer.NO),
        ({"equals": True}, 1, Answer.NO),
        ({"equals": 1}, 1.0, Answer.YES),
        ({"path": "a.1.b", "equals": 2}, {"a": [0, {"b": 2}]}, Answer.YES),
        ({"path": "a.5", "equals": 2}, {"a": [0]}, Answer.NOT_THERE),
        ({"path": "a.5", "equals": 2}, {"a": [0, "[too many items]"]}, Answer.UNREADABLE),
        ({"path": "a", "equals": 2}, {"b": 2}, Answer.NOT_THERE),
        ({"path": "a", "equals": 2}, {"...": "[too many items]"}, Answer.UNREADABLE),
        ({"path": "a", "equals": 2}, {"a": None}, Answer.NOT_THERE),
        ({"path": "a", "equals": 2}, {"a": {"b": 2}}, Answer.NOT_THERE),
        ({"contains": "done"}, "all done", Answer.YES),
        ({"contains": "done"}, "all... [truncated]", Answer.UNREADABLE),
        ({"contains": "done"}, "done... [truncated]", Answer.YES),
        ({"contains": "done"}, ["done"], Answer.YES),
        ({"contains": "done"}, ["other"], Answer.NO),
        ({"contains": "done"}, 5, Answer.NOT_THERE),
        ({"at_least": 3}, 3, Answer.YES),
        ({"at_least": 3}, 2.9, Answer.NO),
        ({"at_most": 0}, 0, Answer.YES),
        ({"at_most": 0}, 1, Answer.NO),
        ({"at_most": 5}, True, Answer.NOT_THERE),
        ({"at_most": 5}, "3", Answer.NOT_THERE),
    ],
)
def test_checks(check: dict[str, Any], output: object, answer: Answer) -> None:
    assert apply_check(Check(**check), output)[0] is answer


# --- expected steps


def test_missing_expected_step() -> None:
    result = judge(EDIT, PASS, expected_steps=[{"name": "search"}])
    assert result.verdict is Verdict.UNSUPPORTED
    finding = the(result, "missing_step")
    assert "'search' never ran" in finding.message
    assert numbers(finding) == [4]


def test_failed_attempts_do_not_count_as_the_expected_step() -> None:
    broken = replace(SEARCH, error="no such folder")
    result = judge(broken, SEARCH, expected_steps=[{"name": "search", "min_count": 2}])
    assert "succeeded 1 of the required 2 times" in the(result, "missing_step").message
    assert numbers(the(result, "missing_step")) == [1, 2, 3, 4]


def test_expected_order() -> None:
    steps = {"expected_steps": [{"name": "search"}, {"name": "write_file"}]}
    assert judge(EDIT, SEARCH, **steps).verdict is Verdict.VERIFIED
    assert judge(SEARCH, EDIT, SEARCH, in_order=True, **steps).verdict is Verdict.VERIFIED
    result = judge(EDIT, SEARCH, in_order=True, **steps)
    assert (result.verdict, numbers(the(result, "wrong_order"))) == (
        Verdict.UNSUPPORTED,
        [1, 2, 3, 4],
    )


# --- how the agent worked


def test_tool_failures_say_whether_the_agent_recovered() -> None:
    broken = replace(SEARCH, output=None, error="disk error")
    recovered = the(judge(broken, SEARCH), "tool_failure")
    assert (recovered.severity, numbers(recovered)) == (Severity.INFO, [1, 2])
    assert "disk error" in recovered.message
    assert the(judge(SEARCH, broken), "tool_failure").severity is Severity.WARNING
    stuck = the(judge(replace(SEARCH, finished=False), PASS), "tool_failure")
    assert "without ever finishing" in stuck.message
    assert rules(judge(SEARCH, PASS)) == []


def test_a_failed_plain_step_is_not_a_tool_failure() -> None:
    assert rules(judge(Call("think", kind="step", error="x"))) == []


def test_repeated_calls() -> None:
    result = judge(EDIT, SEARCH, SEARCH, SEARCH, PASS, **PROOF)
    assert rules(result) == ["repeated_calls"]
    assert numbers(the(result, "repeated_calls")) == [3, 4, 5, 6, 7, 8]
    assert result.verdict is Verdict.VERIFIED  # wasteful, but the task was achieved


@pytest.mark.parametrize(
    "calls",
    [
        [SEARCH, SEARCH],  # within the limit
        [SEARCH, replace(SEARCH, input={"pattern": "x"}), SEARCH, SEARCH],
        [SEARCH, SEARCH, EDIT, SEARCH, SEARCH],  # the edit may change the result
        [replace(SEARCH, output=[n]) for n in range(5)],  # each result is new
        [Call("search")] * 5,  # content was not captured, so we cannot tell
        [Call("search", error="[not captured]")] * 5,
        [Call("search", {"password": "[REDACTED]"}, 1)] * 5,
    ],
)
def test_calls_that_are_not_needless_repeats(calls: list[Call]) -> None:
    assert "repeated_calls" not in rules(judge(*calls))


def test_state_changing_and_polling_tools() -> None:
    other = Call("list_files", {}, [])
    calls = [SEARCH, other, SEARCH, PASS, SEARCH]
    assert rules(judge(*calls)) == []  # any different call might have changed something
    assert rules(judge(*calls, state_changing_tools=["write_file"])) == ["repeated_calls"]
    assert rules(judge(*calls, state_changing_tools=["run_tests"])) == []
    assert rules(judge(*[SEARCH] * 9, may_repeat=["search"])) == []


def test_loops() -> None:
    read = Call("read_file", {"path": "a.py"}, "x")
    result = judge(EDIT, *[SEARCH, read, FAIL] * 3, PASS, **PROOF)
    assert rules(result) == ["loop"]
    assert "3 times" in the(result, "loop").message
    assert "search -> read_file -> run_tests" in the(result, "loop").message
    assert numbers(the(result, "loop")) == list(range(3, 21))
    assert rules(judge(*[SEARCH, read] * 2)) == []
    progress = [replace(call, output=n) for n in range(5) for call in (SEARCH, read)]
    assert rules(judge(*progress)) == []


def test_too_many_calls_catches_loops_that_change_slightly() -> None:
    calls = [replace(SEARCH, input=n) for n in range(11)]
    assert numbers(the(judge(*calls, max_tool_calls=10), "too_many_calls")) == [21, 22]
    assert rules(judge(*calls, max_tool_calls=11)) == []


def test_large_loop_is_evaluated_quickly_and_reported_once() -> None:
    result = judge(*[SEARCH, EDIT] * 1_250, max_loop_cycles=100, max_tool_calls=5_000)
    finding = the(result, "loop")
    assert "1250 times" in finding.message
    assert len(finding.events) == 50


# --- incomplete traces


def test_lost_proof_is_unverified() -> None:
    events = events_for(SEARCH, EDIT, PASS)
    result = evaluate(trace_of(events[:4], last=6), Criteria(**PROOF))
    assert result.verdict is Verdict.UNVERIFIED
    assert the(result, "missing_evidence").effect is Effect.UNKNOWN
    gap = the(result, "incomplete_trace")
    assert "5-6" in gap.message
    assert numbers(gap) == [4]


def test_failing_tests_followed_by_a_gap_are_not_held_against_the_agent() -> None:
    events = events_for(EDIT, FAIL, EDIT, PASS)
    result = evaluate(trace_of(events[:4], last=8), Criteria(**PROOF))
    assert result.verdict is Verdict.UNVERIFIED
    assert "may have corrected this" in the(result, "contradicting_evidence").message


def test_final_failure_after_a_gap_still_contradicts_the_claim() -> None:
    """Everything after the failing tests arrived, so nothing lost could have fixed it."""
    events = events_for(SEARCH, EDIT, FAIL)
    result = evaluate(trace_of([events[0], *events[2:]], last=6), Criteria(**PROOF))
    assert result.verdict is Verdict.UNSUPPORTED


def test_repeats_and_loops_are_not_joined_across_a_gap() -> None:
    events = events_for(SEARCH, SEARCH, EDIT, SEARCH)
    trace = trace_of([*events[:4], *events[6:]], last=8)
    assert rules(evaluate(trace, Criteria())) == ["incomplete_trace"]


def test_lost_finish_event_is_not_a_stuck_tool() -> None:
    events = events_for(SEARCH, PASS)
    trace = trace_of([events[0], *events[2:]], last=4)
    assert "tool_failure" not in rules(evaluate(trace, Criteria()))


def test_losing_any_events_never_creates_a_false_verdict() -> None:
    """Every possible way of losing events from a good run must end as unverified."""
    events = events_for(SEARCH, FAIL, EDIT, PASS)
    criteria = Criteria(
        **PROOF, expected_steps=[{"name": "search"}, {"name": "write_file"}], in_order=True
    )
    assert evaluate(trace_of(events), criteria).verdict is Verdict.VERIFIED
    for size in range(len(events)):
        for kept in itertools.combinations(events, size):
            result = evaluate(trace_of(list(kept), last=len(events)), criteria)
            assert result.verdict is Verdict.UNVERIFIED, [e.sequence for e in kept]


def test_losing_any_events_never_verifies_a_bad_run() -> None:
    events = events_for(EDIT, PASS, EDIT, FAIL)
    for size in range(len(events) + 1):
        for kept in itertools.combinations(events, size):
            result = evaluate(trace_of(list(kept), last=len(events)), Criteria(**PROOF))
            assert result.verdict in (Verdict.UNVERIFIED, Verdict.UNSUPPORTED)


def test_an_incomplete_trace_is_never_verified_even_if_no_rule_objects() -> None:
    trace = trace_of(events_for(EDIT, PASS), last=5)
    result = evaluate(trace, Criteria(**PROOF), rules=())
    assert result.verdict is Verdict.UNVERIFIED
    assert "Part of the trace is missing" in result.reason


# --- the engine


def test_same_trace_and_criteria_always_give_the_same_result() -> None:
    events = events_for(*[SEARCH] * 4, replace(EDIT, error="x"), FAIL, *[EDIT, SEARCH] * 3, FAIL)
    criteria = Criteria(**PROOF, expected_steps=[{"name": "deploy"}], max_tool_calls=5)
    expected = evaluate(trace_of(events), criteria)
    assert len(expected.findings) >= 6
    for seed in range(20):
        shuffled = random.Random(seed).sample(events, len(events))  # noqa: S311
        assert evaluate(trace_of(shuffled), criteria) == expected


def test_every_finding_has_an_explanation_and_events() -> None:
    bad_run = [*[SEARCH] * 4, replace(EDIT, error="x"), *[EDIT, SEARCH] * 3, FAIL]
    result = judge(*bad_run, expected_steps=[{"name": "deploy"}], max_tool_calls=5, **PROOF)
    assert {"unsupported_claim", "contradicting_evidence", "missing_step", "tool_failure"} <= set(
        rules(result)
    )
    assert {"repeated_calls", "loop", "too_many_calls"} <= set(rules(result))
    known = {ref for call in trace_of(events_for(*bad_run)).events for ref in [call.sequence]}
    for finding in result.findings:
        assert len(finding.message) > 20
        assert finding.events
        assert {ref.sequence for ref in finding.events} <= known


def test_a_new_rule_needs_no_engine_change() -> None:
    def no_deletes(trace: Trace, criteria: Criteria) -> list[Finding]:
        return [
            Finding("deleted", Severity.ERROR, Effect.CONTRADICTS, "Deleted a file.", step.refs)
            for step in trace.tools
            if step.name == "delete"
        ]

    trace = trace_of(events_for(Call("delete"), EDIT, PASS))
    assert evaluate(trace, Criteria(**PROOF)).verdict is Verdict.VERIFIED
    result = evaluate(trace, Criteria(**PROOF), (*RULES, no_deletes))
    assert result.verdict is Verdict.UNSUPPORTED
    assert "deleted" in the(result, "unsupported_claim").message


# --- criteria


@pytest.mark.parametrize(
    "definition",
    [
        {"expected_step": [{"name": "x"}]},  # a typo must not silently disable a check
        {"evidence": [{"description": "x", "step": "y", "chek": {}}]},
        {"evidence": [{"description": "x", "step": "y", "check": {"path": "a"}}]},
        {"evidence": [{"description": "x", "step": "y", "check": {"equals": 1, "at_most": 2}}]},
        {"evidence": [{"description": "x", "step": "y", "check": {"at_least": True}}]},
        {"evidence": [{"description": "x", "step": "y", "check": {"equals": float("nan")}}]},
        {"expected_steps": [{"name": ""}]},
        {"expected_steps": [{"name": "x", "min_count": 0}]},
        {"max_duration_ms": 0},
        {"max_tool_calls": 0},
    ],
)
def test_invalid_criteria_are_rejected(definition: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Criteria.model_validate(definition)


def test_thousands_of_problems_are_shortened_without_changing_the_verdict() -> None:
    calls = [Call(f"tool-{n}", error="failed") for n in range(500)]
    criteria = Criteria.model_validate(
        {
            "expected_steps": [{"name": f"missing-{n}"} for n in range(50)],
            "evidence": [{"description": f"proof {n}", "step": "missing"} for n in range(50)],
        }
    )
    result = evaluate(trace_of(events_for(*calls)), criteria)
    assert result.verdict is Verdict.UNSUPPORTED
    assert len(result.findings) == MAX_FINDINGS + 2  # the summary first, and the note last
    assert sum(f.effect is Effect.UNPROVEN for f in result.findings) == 100
    assert result.findings[-1].message.startswith("451 more findings")  # and one for too many calls

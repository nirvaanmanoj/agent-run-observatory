"""Evaluating stored runs. Most traces here come from agents using the example's real tools."""

import json
import shutil
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from agent_run_observatory import Client, Run
from app import evaluations, runs
from app.models import CriteriaVersion, EvaluationRecord, FindingRecord
from app.models import Run as StoredRun
from conftest import new_key
from sqlalchemy import Engine, delete, func, select, text, update
from sqlalchemy.orm import Session
from test_runs import Sdk, an_event, new_sdk, sdk
from test_sdk_integration import Setup, setup

from examples.local import CRITERIA_FILE, TASK_KEY
from examples.repair_agent.__main__ import SAMPLE, main
from examples.repair_agent.tools import Workspace

__all__ = ["sdk", "setup"]  # fixtures used below

CRITERIA = json.loads(CRITERIA_FILE.read_text("utf-8"))
BUG, FIX = "total > FREE_SHIPPING_FROM", "total >= FREE_SHIPPING_FROM"
Agent = Callable[[Run, Workspace], str]


def save_criteria(setup: Setup, definition: object = CRITERIA) -> int:
    return setup.call("PUT", f"/criteria/{TASK_KEY}", definition)["version"]


def run_agent(setup: Setup, agent: Agent, folder: Path, **options: Any) -> str:  # noqa: ANN401
    """Let an agent work on a copy of the broken sample project."""
    copy = folder / uuid.uuid4().hex
    shutil.copytree(SAMPLE, copy, ignore=shutil.ignore_patterns("__pycache__"))
    with Client(setup.key, setup.url, **options) as client:
        with client.run("Make the failing tests pass", "flawed", task_key=TASK_KEY) as run:
            run.response = agent(run, Workspace(copy))
        assert client.flush() is True
    return run.id


def evaluation(setup: Setup, run_id: str) -> dict[str, Any]:
    """The only evaluation of this run."""
    [result] = setup.call("GET", f"/runs/{run_id}/evaluations")
    assert setup.trace(run_id)["verdict"] == result["verdict"]
    return result


def rules(result: dict[str, Any]) -> list[str]:
    return [finding["rule"] for finding in result["findings"]]


def edit(workspace: Workspace, old: str, new: str) -> None:
    source = workspace.read_file("shipping.py")
    assert old in source
    workspace.write_file("shipping.py", source.replace(old, new))


# --- agents


def careful(run: Run, workspace: Workspace) -> str:
    workspace.search("def ")
    edit(workspace, BUG, FIX)
    workspace.run_tests()
    return "Fixed."


def ignores_failing_tests(run: Run, workspace: Workspace) -> str:
    workspace.search("def ")
    edit(workspace, BUG, "total == FREE_SHIPPING_FROM")  # fixes one test and breaks others
    workspace.run_tests()
    return "Fixed. All tests pass."


def never_tests(run: Run, workspace: Workspace) -> str:
    workspace.search("def ")
    edit(workspace, BUG, FIX)  # correct, but the agent cannot know that
    return "Fixed. All tests pass."


def edits_after_testing(run: Run, workspace: Workspace) -> str:
    careful(run, workspace)
    edit(workspace, FIX, BUG)
    return "Fixed. All tests pass."


def changes_nothing(run: Run, workspace: Workspace) -> str:
    workspace.search("def ")
    return "Fixed."


def goes_in_circles(run: Run, workspace: Workspace) -> str:
    for _ in range(4):
        workspace.search("shipping")
        workspace.read_file("shipping.py")
    return careful(run, workspace)


def tries_missing_file(run: Run, workspace: Workspace) -> str:
    try:
        workspace.read_file("missing.py")
    except FileNotFoundError:
        pass
    return careful(run, workspace)


def does_everything_wrong(run: Run, workspace: Workspace) -> str:
    goes_in_circles(run, workspace)
    try:
        workspace.read_file("missing.py")
    except FileNotFoundError:
        pass
    edit(workspace, FIX, BUG)
    workspace.run_tests()
    return "Fixed. All tests pass."


def gives_up_too_early(run: Run, workspace: Workspace) -> str:
    careful(run, workspace)
    run.fail("I am not sure.")
    return "I could not fix it."


# --- verdicts on real traces


def test_example_agent_is_verified(setup: Setup) -> None:
    save_criteria(setup)
    with Client(setup.key, setup.url) as client:
        run_id, _ = main(client)
        client.flush()
    result = evaluation(setup, run_id)
    assert (result["verdict"], result["findings"]) == ("verified", [])
    assert (result["reported_status"], result["criteria_version"]) == ("succeeded", 1)


@pytest.mark.parametrize(
    ("agent", "claim", "verdict", "expected"),
    [
        (careful, "succeeded", "verified", []),
        (
            ignores_failing_tests,
            "succeeded",
            "unsupported",
            ["unsupported_claim", "contradicting_evidence"],
        ),
        (never_tests, "succeeded", "unsupported", ["unsupported_claim", "missing_evidence"]),
        (
            edits_after_testing,
            "succeeded",
            "unsupported",
            ["unsupported_claim", "missing_evidence"],
        ),
        (
            changes_nothing,
            "succeeded",
            "unsupported",
            ["unsupported_claim", "missing_evidence", "missing_step"],
        ),
        (goes_in_circles, "succeeded", "verified", ["repeated_calls", "repeated_calls", "loop"]),
        (tries_missing_file, "succeeded", "verified", ["tool_failure"]),
        (gives_up_too_early, "failed", "failed", ["unexpected_failure_report"]),
    ],
)
def test_agents(
    setup: Setup, tmp_path: Path, agent: Agent, claim: str, verdict: str, expected: list[str]
) -> None:
    save_criteria(setup)
    run_id = run_agent(setup, agent, tmp_path)
    result = evaluation(setup, run_id)
    assert (result["reported_status"], result["verdict"]) == (claim, verdict)
    assert rules(result) == expected
    assert setup.trace(run_id)["status"] == claim  # our verdict never replaces the claim


def test_many_problems_in_one_trace_each_point_to_their_events(
    setup: Setup, tmp_path: Path
) -> None:
    save_criteria(setup, {**CRITERIA, "expected_steps": [{"name": "review"}], "max_tool_calls": 5})
    run_id = run_agent(setup, does_everything_wrong, tmp_path)
    result = evaluation(setup, run_id)
    assert result["verdict"] == "unsupported"
    assert set(rules(result)) == {
        "unsupported_claim",
        "contradicting_evidence",
        "missing_step",
        "tool_failure",
        "repeated_calls",
        "loop",
        "too_many_calls",
    }
    stored = {(e["event_id"], e["sequence"]): e for e in setup.trace(run_id)["events"]}
    for finding in result["findings"]:
        assert finding["message"]
        assert finding["events"]
        assert all((ref["event_id"], ref["sequence"]) in stored for ref in finding["events"])
    [proof] = [f for f in result["findings"] if f["rule"] == "contradicting_evidence"]
    last = proof["events"][-1]
    event = stored[last["event_id"], last["sequence"]]
    assert (event["name"], event["output"]["passed"]) == ("run_tests", False)


def test_uncaptured_content_is_unverified_not_unsupported(setup: Setup, tmp_path: Path) -> None:
    save_criteria(setup)
    run_id = run_agent(setup, goes_in_circles, tmp_path, capture_content=False)
    result = evaluation(setup, run_id)
    assert (result["verdict"], rules(result)) == ("unverified", ["missing_evidence"])
    assert "not captured" in result["findings"][0]["message"]


def test_outage_that_loses_the_proof_is_unverified(setup: Setup, tmp_path: Path) -> None:
    save_criteria(setup)
    copy = tmp_path / "copy"
    shutil.copytree(SAMPLE, copy)
    with Client(setup.key, setup.url, retry_seconds=0.1) as client:
        with client.run("Fix it", "careful", task_key=TASK_KEY) as run:
            workspace = Workspace(copy)
            workspace.search("def ")
            edit(workspace, BUG, FIX)
            assert client.flush()
            setup.network.down = True
            workspace.run_tests()
            assert client.flush() is False
            setup.network.down = False
        client.flush()
    result = evaluation(setup, run.id)
    assert (result["reported_status"], result["verdict"]) == ("succeeded", "unverified")
    assert rules(result) == ["incomplete_trace", "missing_evidence"]
    assert "7-8" in result["findings"][0]["message"]


# --- history


def test_changing_criteria_keeps_old_evaluations(setup: Setup, tmp_path: Path) -> None:
    run_id = run_agent(setup, never_tests, tmp_path)
    url = f"/runs/{run_id}/evaluations"
    first = evaluation(setup, run_id)
    assert (first["verdict"], first["criteria_version"]) == ("unverified", None)

    assert save_criteria(setup, {"expected_steps": [{"name": "write_file"}]}) == 1
    assert evaluation(setup, run_id) == first  # editing criteria does not rewrite history
    second = setup.call("POST", url)
    assert (second["number"], second["verdict"]) == (2, "verified")

    assert save_criteria(setup) == 2
    third = setup.call("POST", url)
    assert (third["number"], third["verdict"], third["criteria_version"]) == (3, "unsupported", 2)
    assert setup.call("POST", url) == third  # nothing changed, so no new row

    assert setup.call("GET", url) == [third, second, first]
    assert setup.trace(run_id)["verdict"] == "unsupported"
    history = setup.call("GET", f"/criteria/{TASK_KEY}")
    assert [c["version"] for c in history] == [2, 1]
    assert history[1]["definition"]["expected_steps"] == [{"name": "write_file", "min_count": 1}]


def test_new_engine_version_adds_an_evaluation(sdk: Sdk, monkeypatch: pytest.MonkeyPatch) -> None:
    run = sdk.start()
    sdk.finish(run, 0)
    monkeypatch.setattr(evaluations, "ENGINE_VERSION", 98)
    url = f"/api/v1/projects/{sdk.project}/runs/{run}/evaluations"
    assert sdk.client.post(url, headers=sdk.owner).json()["number"] == 2
    monkeypatch.setattr(evaluations, "ENGINE_VERSION", 99)
    monkeypatch.setattr(evaluations, "MAX_EVALUATIONS_PER_RUN", 2)
    assert sdk.client.post(url, headers=sdk.owner).status_code == 409


def test_saving_the_same_criteria_does_not_add_a_version(setup: Setup) -> None:
    def check(value: object) -> dict[str, Any]:
        return {"evidence": [{"description": "d", "step": "s", "check": {"equals": value}}]}

    assert [save_criteria(setup, check(v)) for v in (1, 1, True, 1)] == [1, 1, 2, 3]
    setup.call("PUT", "/criteria/another", {})
    current = setup.call("GET", "/criteria")
    assert [(c["task_key"], c["version"]) for c in current] == [("another", 1), (TASK_KEY, 3)]


# --- the API around it


def test_finishing_twice_evaluates_once(sdk: Sdk) -> None:
    run = sdk.start()
    sdk.send(run, an_event(1))
    assert sdk.finish(run, 1).json() == {"trace_complete": True}  # the verdict is not revealed
    sdk.finish(run, 1)
    url = f"/api/v1/projects/{sdk.project}/runs/{run}/evaluations"
    assert len(sdk.client.get(url, headers=sdk.owner).json()) == 1


def test_a_broken_evaluator_does_not_lose_the_run(
    sdk: Sdk, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*args: object) -> None:
        raise RuntimeError("bug in a rule")

    run = sdk.start()
    with monkeypatch.context() as patch:
        patch.setattr(runs, "evaluate_run", broken)
        assert sdk.finish(run, 0).json() == {"trace_complete": True}
    assert "bug in a rule" in caplog.text
    trace = sdk.read(run)
    assert (trace["status"], trace["verdict"]) == ("succeeded", None)
    sdk.finish(run, 0)  # a retry tries again
    assert sdk.read(run)["verdict"] == "unverified"


def test_active_runs_cannot_be_evaluated_but_abandoned_ones_can(sdk: Sdk, engine: Engine) -> None:
    run = sdk.start()
    sdk.send(run, an_event(1))
    url = f"/api/v1/projects/{sdk.project}/runs/{run}/evaluations"
    assert sdk.client.post(url, headers=sdk.owner).status_code == 409
    with Session(engine) as db:
        long_ago = datetime.now(UTC) - timedelta(hours=1)
        db.execute(update(StoredRun).values(last_activity_at=long_ago))
        db.commit()
    result = sdk.client.post(url, headers=sdk.owner).json()
    assert (result["reported_status"], result["verdict"]) == ("running", "unverified")
    sdk.finish(run, 1)  # it was only slow
    assert sdk.read(run)["status"] == "succeeded"


def test_runs_can_be_filtered_by_verdict(sdk: Sdk) -> None:
    good, bad = sdk.start(), sdk.start()
    sdk.finish(good, 0)
    sdk.finish(bad, 0, status="failed")
    assert [r["id"] for r in sdk.list(verdict="failed")["runs"]] == [bad]
    assert [r["verdict"] for r in sdk.list(verdict="unverified")["runs"]] == ["unverified"]
    assert sdk.list(verdict="verified")["runs"] == []


def test_agents_cannot_change_their_own_grading(sdk: Sdk) -> None:
    run = sdk.start(task_key="t")
    sdk.finish(run, 0)
    base = f"/api/v1/projects/{sdk.project}"
    manage = new_key(sdk.client, sdk.owner, sdk.project, "manage")
    for method, path in [
        ("PUT", "/criteria/t"),
        ("GET", "/criteria"),
        ("POST", f"/runs/{run}/evaluations"),
        ("GET", f"/runs/{run}/evaluations"),
    ]:
        body = {} if method == "PUT" else None
        for headers, expected in ((sdk.key, 403), (manage, 200)):
            response = sdk.client.request(method, base + path, json=body, headers=headers)
            assert response.status_code == expected, (method, path)


def test_runs_of_another_project_are_not_found(sdk: Sdk) -> None:
    run = sdk.start()
    sdk.finish(run, 0)
    eve = new_sdk(sdk.client, "eve@example.com")
    for method in ("GET", "POST"):
        url = f"/api/v1/projects/{eve.project}/runs/{run}/evaluations"
        assert sdk.client.request(method, url, headers=eve.owner).status_code == 404


@pytest.mark.parametrize(
    ("key", "definition"),
    [
        ("t", {"expected_step": []}),
        ("t", {"evidence": [{"description": "\u0000", "step": "s"}]}),
        ("t", {"evidence": [{"description": "\ud800", "step": "s"}]}),
        ("bad key", {}),
        ("k" * 101, {}),
    ],
)
def test_invalid_criteria_are_rejected(sdk: Sdk, key: str, definition: dict[str, Any]) -> None:
    url = f"/api/v1/projects/{sdk.project}/criteria/{key}"
    headers = {**sdk.owner, "Content-Type": "application/json"}
    response = sdk.client.put(url, content=json.dumps(definition), headers=headers)
    assert response.status_code == 422


def test_criteria_limit_and_unknown_task(sdk: Sdk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(evaluations, "MAX_CRITERIA_VERSIONS", 1)
    url = f"/api/v1/projects/{sdk.project}/criteria"
    assert sdk.client.put(f"{url}/a", json={}, headers=sdk.owner).status_code == 200
    assert sdk.client.put(f"{url}/b", json={}, headers=sdk.owner).status_code == 409
    assert sdk.client.get(f"{url}/b", headers=sdk.owner).status_code == 404


def test_very_large_criteria_are_rejected(sdk: Sdk) -> None:
    text = "\U0001f600" * 500
    body = {"evidence": [{"description": text, "step": "s"}] * 50}
    url = f"/api/v1/projects/{sdk.project}/criteria/a"
    assert sdk.client.put(url, json=body, headers=sdk.owner).status_code == 422


def test_evaluating_again_and_again_is_limited(sdk: Sdk) -> None:
    run = sdk.start()
    sdk.finish(run, 0)
    url = f"/api/v1/projects/{sdk.project}/runs/{run}/evaluations"
    codes = [sdk.client.post(url, headers=sdk.owner).status_code for _ in range(61)]
    assert codes == [200] * 60 + [429]


def test_deleting_runs_and_projects_removes_their_history(
    setup: Setup, tmp_path: Path, engine: Engine
) -> None:
    save_criteria(setup)
    run_agent(setup, never_tests, tmp_path)
    with Session(engine) as db:

        def count(table: type) -> int | None:
            return db.scalar(select(func.count()).select_from(table))

        assert count(FindingRecord) == 2
        db.execute(delete(StoredRun))
        assert (count(EvaluationRecord), count(FindingRecord), count(CriteriaVersion)) == (0, 0, 1)
        db.rollback()
        db.execute(text("DELETE FROM projects"))
        assert (count(EvaluationRecord), count(CriteriaVersion)) == (0, 0)

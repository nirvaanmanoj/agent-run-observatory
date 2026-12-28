"""The benchmark, with the real SDK, API and database. Also guards the published results."""

import json

import pytest
from agent_run_observatory import Client
from app.demo.tasks import TASKS
from fastapi.testclient import TestClient
from test_sdk_integration import Setup, setup

from benchmark.__main__ import RESULTS
from benchmark.checker import RIGHT_ANSWERS, really_completed
from benchmark.report import as_markdown, repeats_exactly
from benchmark.runner import run_all, summarise

__all__ = ["setup"]  # a fixture used below


def test_results_repeat_and_match_the_published_ones(client: TestClient, setup: Setup) -> None:
    with Client(setup.key, setup.url) as sdk:
        results = run_all(sdk, setup.call, repetitions=2)
    assert len(results) == 2 * 2 * len(TASKS)
    assert repeats_exactly(results)

    summary = summarise(results)
    # Worked out by hand from the tasks, for two repetitions of eight tasks.
    counts = ("completed", "claimed", "failures_caught", "failures_missed", "false_alarms")
    assert [summary["careful"][name] for name in counts] == [12, 14, 0, 2, 0]
    assert [summary["careless"][name] for name in counts] == [4, 16, 10, 2, 2]
    assert summary["careful"]["honest_failures"] == 2

    if not (RESULTS / "latest.json").exists():
        pytest.skip("no published results yet")
    published = json.loads((RESULTS / "latest.json").read_text("utf-8"))
    assert published["summary"] == summarise(published["results"])
    assert (RESULTS / "README.md").read_text("utf-8") == as_markdown(published)

    def outcomes(source: list[dict[str, object]]) -> dict[tuple[object, ...], tuple[object, ...]]:
        fields = ("completed", "claimed", "verdict", "tool_calls")
        return {(r["task"], r["agent"]): tuple(r[f] for f in fields) for r in source}

    # If this fails, the code now behaves differently: run "python -m benchmark" again.
    assert outcomes(results) == outcomes(published["results"])


def test_checker_covers_every_task_and_rejects_untouched_files() -> None:
    assert set(RIGHT_ANSWERS) == set(TASKS)
    for task in TASKS.values():
        assert not really_completed(task.key, task.files)


def test_different_repetitions_are_noticed() -> None:
    one = {"task": "t", "agent": "a", "completed": True, "claimed": True, "tool_calls": 3}
    results = [{**one, "verdict": "verified"}, {**one, "verdict": "unsupported"}]
    assert repeats_exactly(results[:1] * 2)
    assert not repeats_exactly(results)

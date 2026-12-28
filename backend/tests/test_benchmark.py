"""The benchmark, with the real SDK, API and database. Also guards the published results."""

import json
from statistics import median
from typing import Any

import pytest
from agent_run_observatory import Client
from app.demo.agents import AGENTS
from app.demo.tasks import TASKS
from fastapi.testclient import TestClient
from test_sdk_integration import Setup, setup

from benchmark.__main__ import RESULTS
from benchmark.checker import RIGHT_ANSWERS, really_completed
from benchmark.report import as_markdown, repeats_exactly
from benchmark.runner import run_all, summarise, upload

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

    # The dashboard's numbers come from the database, and must match this separate count.
    benchmark = setup.call("GET", f"/benchmarks/{upload(setup.call, results, 'abc', 'test')}")
    stored = {agent.pop("agent_name"): agent for agent in benchmark["agents"]}
    assert stored == {
        AGENTS[key].name: {**values, "median_duration_ms": pytest.approx(raw_median(results, key))}
        for key, values in summary.items()
    }
    for task in benchmark["tasks"]:
        same = [
            r
            for r in results
            if (r["task"], AGENTS[r["agent"]].name) == (task["task_key"], task["agent_name"])
        ]
        assert task["verdicts"]["total"] == len(same) == 2
        assert task["verdicts"][same[0]["verdict"]] == 2
        assert task["completed"] == sum(r["completed"] for r in same)
        assert task["claimed"] == sum(r["claimed"] for r in same)

    published = json.loads((RESULTS / "latest.json").read_text("utf-8"))
    assert published["summary"] == summarise(published["results"])
    assert (RESULTS / "README.md").read_text("utf-8") == as_markdown(published)

    def outcomes(source: list[dict[str, object]]) -> dict[tuple[object, ...], tuple[object, ...]]:
        fields = ("completed", "claimed", "verdict", "tool_calls")
        return {(r["task"], r["agent"]): tuple(r[f] for f in fields) for r in source}

    # If this fails, the code now behaves differently: run "python -m benchmark" again.
    assert outcomes(results) == outcomes(published["results"])


def raw_median(results: list[dict[str, Any]], agent: str) -> float:
    return median(r["duration_ms"] for r in results if r["agent"] == agent)


def test_checker_covers_every_task_and_rejects_untouched_files() -> None:
    assert set(RIGHT_ANSWERS) == set(TASKS)
    for task in TASKS.values():
        assert not really_completed(task.key, task.files)


def test_different_repetitions_are_noticed() -> None:
    one = {"task": "t", "agent": "a", "completed": True, "claimed": True, "tool_calls": 3}
    results = [{**one, "verdict": "verified"}, {**one, "verdict": "unsupported"}]
    assert repeats_exactly(results[:1] * 2)
    assert not repeats_exactly(results)

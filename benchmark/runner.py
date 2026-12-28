"""Run every agent on every task through the real SDK and API, then count what happened."""

import json
import urllib.request
from collections.abc import Callable
from statistics import median
from typing import Any

from agent_run_observatory import Client
from app.demo.agents import AGENTS, Agent
from app.demo.tasks import CRITERIA, TASKS, Task
from app.demo.workspace import Workspace

from benchmark.checker import really_completed

# Calls (method, path inside the project, body) with a "manage" key and returns the JSON reply.
Api = Callable[[str, str, object], Any]


def http_api(url: str, project: str, key: str) -> Api:
    def call(method: str, path: str, body: object = None) -> Any:  # noqa: ANN401
        request = urllib.request.Request(  # noqa: S310 (the server the user chose)
            f"{url.rstrip('/')}/api/v1/projects/{project}{path}",
            data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            method=method,
        )
        with urllib.request.urlopen(request, timeout=90) as response:  # noqa: S310
            return json.loads(response.read())

    return call


def run_all(client: Client, api: Api, repetitions: int) -> list[dict[str, Any]]:
    """One result for each agent, task and repetition."""
    for task in TASKS.values():
        api("PUT", f"/criteria/{task.key}", CRITERIA.model_dump(mode="json", exclude_none=True))
    results = [
        run_one(client, agent, task, repetition)
        for repetition in range(1, repetitions + 1)
        for task in TASKS.values()
        for agent in AGENTS.values()
    ]
    for result in results:
        run = api("GET", f"/runs/{result['run_id']}", None)
        if not run["trace_complete"] or run["verdict"] is None:
            raise RuntimeError(f"No complete trace or no verdict for {result}.")
        result["claimed"] = run["status"] == "succeeded"
        result["verdict"] = run["verdict"]
        result["duration_ms"] = run["duration_ms"]
        result["tool_calls"] = sum(
            event["type"] == "step_started" and event["kind"] == "tool" for event in run["events"]
        )
    return results


def run_one(client: Client, agent: Agent, task: Task, repetition: int) -> dict[str, Any]:
    with client.run(
        task=task.instructions,
        agent_name=agent.name,
        task_key=task.key,
        agent_config={"scripted": True, "benchmark": True},
    ) as run:
        workspace = Workspace(task.files, task.checks, run)
        answer = agent.work(task, workspace)
        run.response = answer.text
        if not answer.claims_success:
            run.fail("The agent could not complete the task.")
    # The agents are faster than the network, so many runs at once would overflow the SDK's queue.
    if not client.flush(timeout=120):
        raise RuntimeError("A trace was not delivered, so there is no fair result.")
    return {
        "run_id": run.id,
        "agent": agent.key,
        "task": task.key,
        "repetition": repetition,
        "completed": really_completed(task.key, workspace.files),
    }


def upload(api: Api, results: list[dict[str, Any]], code_version: str, environment: str) -> str:
    """Store the comparison, so the dashboard can show it. Returns its ID."""
    checked = [{"run_id": r["run_id"], "completed": r["completed"]} for r in results]
    body = {"code_version": code_version, "environment": environment, "results": checked}
    return api("POST", "/benchmarks", body)["id"]


def summarise(results: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """What each agent achieved, and how well the verdicts matched the independent check."""
    return {agent: _summary([r for r in results if r["agent"] == agent]) for agent in AGENTS}


def _summary(results: list[dict[str, Any]]) -> dict[str, Any]:
    def count(**wanted: object) -> int:
        return sum(all(r[name] == value for name, value in wanted.items()) for r in results)

    return {
        "runs": len(results),
        "completed": count(completed=True),
        "claimed": count(claimed=True),
        "false_claims": count(claimed=True, completed=False),
        # Of those false claims:
        "failures_caught": count(claimed=True, completed=False, verdict="unsupported"),
        "failures_missed": count(claimed=True, completed=False, verdict="verified"),
        # Work that was right, but was not believed:
        "false_alarms": count(claimed=True, completed=True, verdict="unsupported"),
        "honest_failures": count(claimed=False, completed=False),
        "undecided": count(verdict="unverified"),
        "median_tool_calls": median(r["tool_calls"] for r in results),
        "median_duration_ms": round(median(r["duration_ms"] for r in results), 2),
    }

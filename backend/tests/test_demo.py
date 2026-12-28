"""The public demo: what visitors can do, and what they must never reach."""

from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from app.demo import routes
from app.demo.agents import AGENTS
from app.demo.tasks import TASKS
from app.demo.workspace import Workspace
from conftest import Headers, new_key, new_project, new_user
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from test_runs import Sdk

DEMO = "/api/v1/public/demo"


def start(client: TestClient, task: str, agent: str) -> str:
    response = client.post(f"{DEMO}/runs", json={"task": task, "agent": agent})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def private_run(client: TestClient) -> tuple[Headers, str]:
    """A user, and a run in their own project."""
    ada = new_user(client, "ada@example.com")
    project = new_project(client, ada)
    return ada, Sdk(client, new_key(client, ada, project), ada, project).start()


def result(client: TestClient, run_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    run = client.get(f"{DEMO}/runs/{run_id}").json()
    return run, client.get(f"{DEMO}/runs/{run_id}/evaluations").json()[0]


EXPECTED = {  # task: verdict on the careful agent, and on the careless one
    "fix-settings": ("verified", "unsupported"),
    "total-invoices": ("verified", "unsupported"),
    "remove-duplicates": ("verified", "unsupported"),
    "rename-setting": ("verified", "unsupported"),
    "convert-dates": ("verified", "verified"),  # wrongly: its checks are too weak on purpose
    "update-stock": ("verified", "unsupported"),
    "hide-emails": ("verified", "verified"),
    "find-phone": ("failed", "unsupported"),
}


def test_every_task_and_agent(client: TestClient) -> None:
    offered = client.get(f"{DEMO}/choices").json()
    assert [task["key"] for task in offered["tasks"]] == list(EXPECTED)
    for task in offered["tasks"]:
        verdicts = []
        for agent in offered["agents"]:
            run, evaluation = result(client, start(client, task["key"], agent["key"]))
            assert run["trace_complete"] is True
            assert (run["task"], run["agent_name"]) == (task["description"], agent["title"])
            assert evaluation["criteria_version"] == 1
            verdicts.append(evaluation["verdict"])
        assert tuple(verdicts) == EXPECTED[task["key"]], task["key"]


def test_findings_explain_the_careless_agent(client: TestClient) -> None:
    _, evaluation = result(client, start(client, "total-invoices", "careless"))
    rules = {finding["rule"] for finding in evaluation["findings"]}
    assert rules == {"unsupported_claim", "missing_evidence", "repeated_calls", "loop"}
    _, evaluation = result(client, start(client, "fix-settings", "careless"))
    assert "contradicting_evidence" in {finding["rule"] for finding in evaluation["findings"]}


def test_the_careful_agent_undoes_a_change_that_failed(client: TestClient) -> None:
    task = TASKS["find-phone"]
    workspace = Workspace(task.files, task.checks, routes.Recorder())
    assert AGENTS["careful"].work(task, workspace).claims_success is False
    assert workspace.files == task.files


@pytest.mark.parametrize(
    "body",
    [
        {"task": "other", "agent": "careful"},
        {"task": "fix-settings", "agent": "other"},
        {"task": "fix-settings"},
        {"task": "fix-settings", "agent": "careful", "files": {"a": "b"}},
        {"task": "fix-settings", "agent": "careful", "project_id": str(routes.PROJECT_ID)},
    ],
)
def test_visitors_can_only_choose(client: TestClient, body: dict[str, Any]) -> None:
    assert client.post(f"{DEMO}/runs", json=body).status_code == 422
    assert client.get(f"{DEMO}/runs").json() == []


def test_the_demo_cannot_reach_other_projects(client: TestClient) -> None:
    ada, private = private_run(client)
    for _ in range(2):  # before and after the demo project exists
        for path in ("", "/evaluations"):
            assert client.get(f"{DEMO}/runs/{private}{path}").status_code == 404
        assert private not in [run["id"] for run in client.get(f"{DEMO}/runs").json()]
        demo = start(client, "hide-emails", "careful")
    # Nor can a user reach the demo's project through the private routes.
    base = f"/api/v1/projects/{routes.PROJECT_ID}"
    for path in (base, f"{base}/runs", f"{base}/runs/{demo}", f"{base}/api-keys"):
        assert client.get(path, headers=ada).status_code == 404


def test_nobody_can_use_the_demo_account(client: TestClient) -> None:
    start(client, "hide-emails", "careful")
    account = {"email": routes.OWNER_EMAIL, "password": "no login"}
    assert client.post("/api/v1/auth/login", json=account).status_code == 422
    account["password"] = "correct horse battery"
    assert client.post("/api/v1/auth/register", json=account).status_code == 422


def test_demo_limits(client: TestClient) -> None:
    choice = {"task": "hide-emails", "agent": "careful"}
    codes = Counter(client.post(f"{DEMO}/runs", json=choice).status_code for _ in range(21))
    assert codes == {201: 20, 429: 1}
    reads = Counter(client.get(f"{DEMO}/choices").status_code for _ in range(120))
    assert reads[429] > 0


def test_old_demo_runs_make_room(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(routes, "MAX_DEMO_RUNS", 3)
    ids = [start(client, "hide-emails", "careful") for _ in range(5)]
    assert [run["id"] for run in client.get(f"{DEMO}/runs").json()] == ids[:1:-1]


def test_demo_runs_are_kept_for_a_week(client: TestClient, engine: Engine) -> None:
    private_run(client)
    start(client, "hide-emails", "careful")
    query = "SELECT p.is_demo, r.expires_at FROM runs r JOIN projects p ON p.id = r.project_id"
    with engine.connect() as connection:
        expiry = dict(connection.execute(text(query)).all())
    now = datetime.now(UTC)
    assert timedelta(days=6) < expiry[True] - now <= timedelta(days=7)
    assert timedelta(days=29) < expiry[False] - now <= timedelta(days=30)

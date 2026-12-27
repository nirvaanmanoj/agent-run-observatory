"""The example agent, using its real tools and sending to the real API."""

import os
from pathlib import Path

import pytest
from agent_run_observatory import Client
from fastapi.testclient import TestClient
from test_sdk_integration import Setup, setup

from examples import local
from examples.repair_agent.__main__ import SAMPLE, main
from examples.repair_agent.tools import Workspace

__all__ = ["setup"]  # a fixture used below


def test_agent_fixes_the_bug_and_the_trace_proves_it(setup: Setup) -> None:
    before = (SAMPLE / "shipping.py").read_text("utf-8")
    with Client(setup.key, setup.url) as sdk:
        run_id, answer = main(sdk)
        assert sdk.flush() is True
    assert answer == "Fixed: changed '>' to '>=' on line 11 of shipping.py. All 6 tests pass."
    assert (SAMPLE / "shipping.py").read_text("utf-8") == before  # it worked on a copy

    trace = setup.trace(run_id)
    assert (trace["status"], trace["trace_complete"]) == ("succeeded", True)
    tests = [
        event["output"]
        for event in trace["events"]
        if event["name"] == "run_tests" and event["type"] == "step_finished"
    ]
    assert tests[0]["failures"] == ["test_free_from_50"]
    assert [result["passed"] for result in tests] == [False, False, True, True]
    steps = [e["name"] for e in trace["events"] if e["kind"] == "step" and e["output"] is None]
    assert steps[0] == "understand"
    assert "Trace:  complete" in local.describe(trace)


def test_agent_makes_the_same_decisions_every_time(setup: Setup) -> None:
    with Client(setup.key, setup.url) as sdk:
        runs = [main(sdk)[0] for _ in range(2)]
        sdk.flush()
    first, second = (
        [(e["sequence"], e["name"], e["type"], e["input"], e["output"]) for e in t["events"]]
        for t in map(setup.trace, runs)
    )
    assert first == second


def test_agent_admits_when_it_cannot_fix_the_bug(setup: Setup, tmp_path: Path) -> None:
    (tmp_path / "greet.py").write_text("def greet() -> str:\n    return 'hi' + '!'\n")
    (tmp_path / "test_greet.py").write_text(
        "import unittest\nfrom greet import greet\n\n"
        "class T(unittest.TestCase):\n"
        "    def test_greet(self) -> None:\n        self.assertEqual(greet(), 'hello!')\n"
    )
    with Client(setup.key, setup.url) as sdk:
        run_id, answer = main(sdk, tmp_path)
        sdk.flush()
    assert answer == "I could not fix it. Still failing: test_greet."
    assert setup.trace(run_id)["status"] == "failed"


def test_agent_works_without_a_server() -> None:
    client = Client("k", "http://127.0.0.1:1", close_timeout=0.1)
    assert main(client)[1].startswith("Fixed")
    assert client.close() is False


def test_tools_cannot_leave_the_workspace(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path)
    for path in ("../outside.txt", str(Path(os.sep) / "etc" / "passwd")):
        with pytest.raises(PermissionError):
            workspace.read_file(path)
        with pytest.raises(PermissionError):
            workspace.write_file(path, "x")


def test_local_setup_creates_a_working_key(
    client: TestClient, setup: Setup, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = local.Api(setup.url)
    api.log_in("new@example.com", "correct horse battery", register=True)
    assert api.latest_run() is None
    env = tmp_path / ".env"
    env.write_text("SECRET_KEY=keep\nARO_API_KEY=old\n")
    local.save_key(api.new_key(), env)
    assert env.read_text().startswith("SECRET_KEY=keep\nARO_API_KEY=aro_")
    monkeypatch.delenv("ARO_API_KEY", raising=False)
    local.load_env(env)
    with Client(url=setup.url) as sdk, sdk.run("t", "a") as run:
        pass
    monkeypatch.delenv("ARO_API_KEY")
    latest = api.latest_run()
    assert latest is not None
    assert latest["id"] == run.id
    assert (api.save_criteria(), api.save_criteria()) == (1, 1)
    assert "Verdict: UNVERIFIED" in local.describe_evaluation(latest["evaluations"][0])

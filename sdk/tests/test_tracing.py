"""What gets recorded."""

import asyncio
import threading

import pytest
from agent_run_observatory import Client, tool
from conftest import FakeBackend


def test_nested_steps_are_recorded_in_order(client: Client, backend: FakeBackend) -> None:
    with client.run("Fix it", "fixer", task_key="fix", agent_config={"v": 1}) as run:
        with run.step("plan"), run.tool("search", {"query": "bug"}) as search:
            search.output = ["a.py"]
        with run.model("decide") as decide:
            decide.output = "edit"
        run.response = "Done"
    assert client.flush() is True

    registered = backend.runs[run.id]
    assert (registered["task"], registered["agent_name"]) == ("Fix it", "fixer")
    assert (registered["task_key"], registered["agent_config"]) == ("fix", {"v": 1})
    trace = backend.trace(run.id)
    assert [(e["sequence"], e["type"], e["name"]) for e in trace] == [
        (1, "step_started", "plan"),
        (2, "step_started", "search"),
        (3, "step_finished", "search"),
        (4, "step_finished", "plan"),
        (5, "step_started", "decide"),
        (6, "step_finished", "decide"),
    ]
    plan, search_start, search_end = trace[0], trace[1], trace[2]
    assert plan["parent_step_id"] is None
    assert search_start["parent_step_id"] == plan["step_id"]
    assert search_end["step_id"] == search_start["step_id"]
    assert (search_end["input"], search_end["output"]) == ({"query": "bug"}, ["a.py"])
    assert search_end["duration_ms"] >= 0
    assert trace[4]["parent_step_id"] is None
    assert len({event["event_id"] for event in trace}) == 6
    end = backend.finished[run.id]
    assert (end["status"], end["final_response"], end["last_sequence"]) == ("succeeded", "Done", 6)


def test_exception_in_a_tool_is_recorded_and_still_reaches_the_agent(
    client: Client, backend: FakeBackend
) -> None:
    error = ValueError("no such file")
    with client.run("t", "a") as run:
        with pytest.raises(ValueError) as caught, run.tool("read"):
            raise error
        with run.tool("retry") as retry:
            retry.output = "ok"
    client.flush()
    assert caught.value is error  # the agent's own exception, not a wrapper
    failed, retried = backend.trace(run.id)[1], backend.trace(run.id)[3]
    assert (failed["status"], failed["error"]) == ("error", "ValueError: no such file")
    assert (retried["status"], retried["parent_step_id"]) == ("ok", None)
    assert backend.finished[run.id]["status"] == "succeeded"  # the agent recovered


@pytest.mark.parametrize("error", [RuntimeError("boom"), KeyboardInterrupt(), SystemExit(1)])
def test_exception_ends_the_run_as_failed(
    client: Client, backend: FakeBackend, error: BaseException
) -> None:
    with pytest.raises(type(error)), client.run("t", "a") as run, run.step("s"):
        raise error
    client.flush()
    end = backend.finished[run.id]
    assert end["status"] == "failed"
    assert end["error"].startswith(type(error).__name__)
    assert backend.trace(run.id)[-1]["status"] == "error"
    assert backend.is_complete(run.id)


def test_failures_can_be_reported_without_exceptions(client: Client, backend: FakeBackend) -> None:
    with client.run("t", "a") as run:
        with run.tool("tests") as step:
            step.output = {"exit_code": 1}
            step.fail("2 tests failed")
        run.fail("could not fix it")
    client.flush()
    assert backend.trace(run.id)[1]["error"] == "2 tests failed"
    assert backend.trace(run.id)[1]["output"] == {"exit_code": 1}
    assert backend.finished[run.id]["status"] == "failed"
    assert backend.finished[run.id]["error"] == "could not fix it"


def test_run_without_a_with_block(client: Client, backend: FakeBackend) -> None:
    run = client.run("t", "a")
    with run.tool("x"):
        pass
    run.end()
    run.end()
    with run.tool("too late"):
        pass
    client.flush()
    assert len(backend.trace(run.id)) == 2
    assert backend.is_complete(run.id)
    assert sum(path.endswith("/finish") for path, _ in backend.requests) == 1


def test_tool_decorator(client: Client, backend: FakeBackend) -> None:
    @tool
    def login(user: str, password: str) -> str:
        """Docs."""
        return f"hello {user}"

    assert login("outside", "x") == "hello outside"  # no run: just a function
    assert login.__doc__ == "Docs."
    with client.run("t", "a") as run, run.step("outer"):
        assert login("bob", password="hunter2") == "hello bob"
        with pytest.raises(TypeError):
            login()  # type: ignore[call-arg]
    client.flush()
    trace = backend.trace(run.id)
    assert trace[1]["input"] == {"user": "bob", "password": "[REDACTED]"}
    assert trace[2]["output"] == "hello bob"
    assert trace[1]["parent_step_id"] == trace[0]["step_id"]
    assert "TypeError" in trace[4]["error"]


def test_decorated_methods_do_not_record_self(client: Client, backend: FakeBackend) -> None:
    class Files:
        @tool
        def read(self, path: str) -> str:
            return path

    with client.run("t", "a") as run:
        assert Files().read("a.py") == "a.py"
    client.flush()
    assert backend.trace(run.id)[0]["input"] == {"path": "a.py"}


def test_async_tools_running_together_keep_their_own_parents(
    client: Client, backend: FakeBackend
) -> None:
    @tool
    async def fetch(name: str) -> str:
        await asyncio.sleep(0.01)
        return name

    async def branch(name: str) -> None:
        with run.step(name):
            assert await fetch(name) == name

    async def main() -> None:
        await asyncio.gather(branch("a"), branch("b"))

    with client.run("t", "a") as run:
        asyncio.run(main())
    client.flush()
    trace = backend.trace(run.id)
    names = {e["step_id"]: e["name"] for e in trace if e["kind"] == "step"}
    fetches = [e for e in trace if e["name"] == "fetch" and e["type"] == "step_finished"]
    assert {names[e["parent_step_id"]] for e in fetches} == {"a", "b"}
    assert all(names[e["parent_step_id"]] == e["output"] for e in fetches)


def test_many_threads_share_one_gapless_sequence(client: Client, backend: FakeBackend) -> None:
    def work() -> None:
        for _ in range(25):
            with run.tool("t"):
                pass

    with client.run("t", "a") as run:
        threads = [threading.Thread(target=work) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    assert client.flush()
    assert len(backend.trace(run.id)) == 400
    assert backend.is_complete(run.id)


def test_two_runs_do_not_mix(client: Client, backend: FakeBackend) -> None:
    with client.run("1", "a") as first, client.run("2", "b") as second:
        with first.tool("one"):  # the current run is "second", but this belongs to "first"
            pass
        with second.tool("two"):
            pass
    client.flush()
    assert {e["name"] for e in backend.trace(first.id)} == {"one"}
    assert {e["name"] for e in backend.trace(second.id)} == {"two"}
    assert backend.trace(first.id)[0]["parent_step_id"] is None
    assert backend.is_complete(first.id)
    assert backend.is_complete(second.id)


def test_content_capture_can_be_turned_off(backend: FakeBackend) -> None:
    with Client("k", backend.url, capture_content=False) as client:
        with client.run("Fix it", "a", agent_config={"x": "private"}) as run:
            with run.tool("read", "private") as step:
                step.output = "private"
                step.fail("private")
            run.response = "private"
            run.fail("private")
    assert "private" not in repr(backend.requests)
    assert backend.runs[run.id]["task"] == "Fix it"
    assert [e["name"] for e in backend.trace(run.id)] == ["read", "read"]
    assert backend.trace(run.id)[1]["status"] == "error"
    assert backend.finished[run.id]["status"] == "failed"
    assert backend.is_complete(run.id)


def test_values_are_copied_when_recorded(client: Client, backend: FakeBackend) -> None:
    todo = ["a"]
    with client.run("t", "a") as run:
        with run.tool("x", todo):
            todo.append("b")
    client.flush()
    assert backend.trace(run.id)[0]["input"] == ["a"]

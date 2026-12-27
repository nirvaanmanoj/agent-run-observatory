# Agent Run Observatory

Record what a Python AI agent does, then check whether it really achieved its goal.

**An agent claiming success does not mean the task succeeded.** This project will compare the claim
with recorded evidence, using deterministic rules instead of asking another LLM.

> **Status: early development.** The Python SDK sends traces, and the backend stores and returns them.
> There is no evaluation or dashboard yet, so nothing judges a trace. "Agent Run Observatory" is a temporary name.

- [Current status](PROJECT_STATUS.md)
- [Plan and milestones](docs/PROJECT_PLAN.md)
- [Proposed architecture](docs/ARCHITECTURE.md)
- [Engineering decisions](docs/ENGINEERING_DECISIONS.md)
- [Development guide](docs/DEVELOPMENT.md): database setup, daily commands, Docker Compose

## Record an agent

```python
from agent_run_observatory import Client, tool


@tool  # records every call made during a run
def search(query: str) -> list[str]: ...


with Client(api_key="aro_...", url="http://127.0.0.1:8000") as client:
    with client.run(task="Fix the bug", agent_name="fixer") as run:
        search("bug")
        with run.tool("run_tests", input={"path": "tests"}) as step:
            step.output = {"passed": True}
        run.response = "Fixed"
```

Events are sent in the background. If the server is down, the agent carries on, and anything lost is
reported as a gap in the trace. The SDK uses only Python's standard library.

[examples/repair_agent](examples/repair_agent) is a working agent that finds and fixes a bug by editing
code and running tests. The [development guide](docs/DEVELOPMENT.md) shows how to run it.

## Set up on Windows

Needs Python 3.13, Node.js 26 and PostgreSQL 18 (see the development guide). Run in PowerShell from the project folder:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e "backend[dev]" -e "sdk[dev]"
cd frontend
npm.cmd ci
```

## Run the checks

From the project folder:

```powershell
.venv\Scripts\ruff check .
.venv\Scripts\ruff format --check .
.venv\Scripts\python -m pytest backend
.venv\Scripts\python -m pytest sdk
```

From `frontend`:

```powershell
npm.cmd run lint
npm.cmd run typecheck
npm.cmd test
npm.cmd run build
```

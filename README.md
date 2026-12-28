# Agent Run Observatory

Record what a Python AI agent does, then check whether it really achieved its goal.

**An agent claiming success does not mean the task succeeded.** This project compares the claim
with recorded evidence, using deterministic rules instead of asking another LLM.

> **Status: early development.** The Python SDK sends traces, and the backend stores and evaluates them.
> A web dashboard shows each claim beside the evidence. "Agent Run Observatory" is a temporary name.

**Live site: https://agent-run-observatory-998.pages.dev** (free hosting: the first visit after a quiet period can take about a minute).
The [demo](https://agent-run-observatory-998.pages.dev/demo) needs no account.

- [Current status](PROJECT_STATUS.md)
- [Plan and milestones](docs/PROJECT_PLAN.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Engineering decisions](docs/ENGINEERING_DECISIONS.md)
- [Security review](docs/SECURITY.md): what is protected, and what is not
- [Deployment guide](docs/DEPLOYMENT.md): Cloudflare Pages, Render and Neon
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

To see the results, run the dashboard: `npm.cmd run dev` in `frontend`, then http://localhost:5173.

[examples/repair_agent](examples/repair_agent) is a working agent that finds and fixes a bug by editing
code and running tests. The [development guide](docs/DEVELOPMENT.md) shows how to run it.

## Does it work?

Two agents do the same 8 tasks with the same tools and ideas. One checks its work, the other just claims success.
An independent checker then looks at the files they produced. The
[benchmark results](benchmark/results/README.md) show the false claims that were caught, and also the ones that
were missed and why.

## Say what success means

```json
{
  "evidence": [{
    "description": "All tests pass after the last edit",
    "step": "run_tests",
    "after": "write_file",
    "check": { "path": "passed", "equals": true }
  }]
}
```

| Verdict | Meaning |
|---|---|
| `verified` | The trace is complete and contains the required proof |
| `unsupported` | The agent claimed success, but the proof is missing or shows the opposite |
| `failed` | The agent reported failure or ran too long |
| `unverified` | We cannot know: no criteria, or part of the trace is missing |

Every problem found is explained and points to the events that show it. Repeated calls, loops and tool
failures are reported too. See [the rules](docs/ARCHITECTURE.md#evaluation).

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
npm.cmd run e2e
```

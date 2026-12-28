# Agent Run Observatory

Record what a Python AI agent does, then check whether it really achieved its goal.

**An agent claiming success does not mean the task succeeded.** This project compares the claim
with recorded evidence, using deterministic rules instead of asking another LLM.

![A demo run: the agent says it succeeded, and the evidence shows that it did not](docs/images/false-claim.png)

**Live site: https://agent-run-observatory-998.pages.dev.** The
[demo](https://agent-run-observatory-998.pages.dev/demo) needs no account. Hosting is free, so the first visit
after a quiet period can take about a minute.

> **Status:** a working personal project, not a commercial service. "Agent Run Observatory" is a temporary name.

- [SDK guide](sdk/README.md): record your own agent and say what success means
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


with Client() as client:  # reads ARO_API_KEY and ARO_URL
    with client.run(task="Fix the bug", agent_name="fixer") as run:
        search("bug")
        with run.tool("run_tests", input={"path": "tests"}) as step:
            step.output = {"passed": True}
        run.response = "Fixed"
```

Events are sent in the background. If the server is down, the agent carries on, and anything lost is
reported as a gap in the trace. The SDK uses only Python's standard library.

The [SDK guide](sdk/README.md) shows how to install it and send your first run to the live site.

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

## Run it on Windows

Needs Git, Python 3.13, Node.js 26 and PostgreSQL 18. The
[development guide](docs/DEVELOPMENT.md#install-postgresql-without-administrator-rights) shows how to install
PostgreSQL and create its two databases. Then, in PowerShell:

1. Get the code and its packages:

   ```powershell
   git clone https://github.com/nirvaanmanoj/agent-run-observatory
   cd agent-run-observatory
   python -m venv .venv
   .venv\Scripts\python -m pip install -e "backend[dev]" -e "sdk[dev]"
   npm.cmd --prefix frontend ci
   Copy-Item .env.example .env
   ```

2. Open `.env`. Replace `YOUR_PASSWORD` twice with the password of the `aro_app` database account, and fill in
   `SECRET_KEY`. The comment above it shows how to create one.
3. Create the tables and start the backend:

   ```powershell
   .venv\Scripts\python -m app.migrate
   .venv\Scripts\uvicorn app.main:create_app --factory
   ```

4. In a second PowerShell window, in the same folder, start the dashboard:

   ```powershell
   npm.cmd --prefix frontend run dev
   ```

5. Open http://localhost:5173. **Try the demo** works at once.
6. To see a real agent, run these in a third window. The first asks for an email and password, creates a local
   account and saves its API key in `.env`. Then log in to the dashboard with that account.

   ```powershell
   .venv\Scripts\python -m examples.local setup
   .venv\Scripts\python -m examples.repair_agent
   ```

## Run the checks

From the project folder, with PostgreSQL running. The backend tests erase the test database.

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

## License

[MIT](LICENSE)

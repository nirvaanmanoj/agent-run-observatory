# Agent Run Observatory

Record what a Python AI agent does, then check whether it really achieved its goal.

**An agent claiming success does not mean the task succeeded.** This project will compare the claim
with recorded evidence, using deterministic rules instead of asking another LLM.

> **Status: early development.** The backend API supports accounts, projects, API keys, and storing and
> reading traces. There is no SDK, evaluation or dashboard yet. "Agent Run Observatory" is a temporary name.

- [Current status](PROJECT_STATUS.md)
- [Plan and milestones](docs/PROJECT_PLAN.md)
- [Proposed architecture](docs/ARCHITECTURE.md)
- [Engineering decisions](docs/ENGINEERING_DECISIONS.md)
- [Development guide](docs/DEVELOPMENT.md): database setup, daily commands, Docker Compose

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

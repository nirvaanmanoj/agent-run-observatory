# Project Status

Last updated: 2026-12-27

## What this is

Agent Run Observatory (temporary name) records AI agent runs through a Python SDK, checks them against
defined success criteria with deterministic rules, and shows the results in a web dashboard.

## Where we are

**Milestones 0, 1 and 2 are complete and verified in CI.** Milestone 3 has not started.

- Built: accounts and login sessions, projects, API keys, trace ingestion, listing and reading runs
- Not started: milestones 3-10 (SDK, evaluators, dashboard, deployment, benchmark and so on)
- Deployment: none, no URLs

Database: `users`, `sessions`, `refresh_tokens`, `projects`, `api_keys`, `runs`, `events`.
Migrations 0001-0004. Planned tables are in `docs/ARCHITECTURE.md`.

API under `/api/v1`: `/health`, `/health/ready`, `/auth/{register,login,refresh,logout,me}`,
`/projects`, `/projects/{id}/api-keys`, `/projects/{id}/runs`, and for the SDK `POST /runs`,
`/runs/{id}/events`, `/runs/{id}/finish`.

Environment variables: `DATABASE_URL`, `SECRET_KEY`, `ENVIRONMENT`, `ALLOWED_ORIGINS`,
`TEST_DATABASE_URL`, `COMPOSE_DB_PASSWORD` (Compose only), `POSTGRES_ADMIN_PASSWORD` (unused by the app).

## Important files

- `docs/PROJECT_PLAN.md`: milestones, benchmark, hosting
- `docs/ARCHITECTURE.md`: schema, API, SDK and login session design
- `docs/ENGINEERING_DECISIONS.md`: choices and trade-offs
- `docs/DEVELOPMENT.md`: setup and daily commands
- `backend/app`: `main.py`, `config.py`, `db.py`, `models.py`, `migrations/`; `auth.py`, `security.py`,
  `rate_limit.py`; `dependencies.py` (who may call what); `projects.py`; `runs.py`, `redaction.py`
- `sdk/src/agent_run_observatory`, `frontend/src`: empty packages with smoke tests
- `scripts/db.ps1`: start and stop local PostgreSQL. `compose.yaml`: database and backend
- `.github/workflows/ci.yml`: lint, tests, frontend build, Compose recovery and persistence test

## Tests

Passing locally and in CI on 2026-12-27: backend (146), SDK (1), frontend (1), all linting, type check,
build. Backend tests take about 30 seconds.
CI also checks that Compose recovers from a database restart and keeps its data. Checked by hand: one running app process recovered from a database stop, restart and crash.

Known warning: Starlette deprecates `httpx` in its test client in favour of `httpx2`. Harmless for now.

## Repository

- Folder: `C:\dev\agent-run-observatory`. The old OneDrive copy is a frozen backup; do not edit it.
- GitHub: https://github.com/nirvaanmanoj/agent-run-observatory (public), branch `main`
- Commits must use the user's GitHub noreply email, set for this repository only.
- Latest commit: run `git log -1`

## Development machine

- Windows 11 Home 22H2, 8 GB RAM, Python 3.13.17, Node 26.13.1, Git 2.56.1
- GitHub CLI 2.108.0 is installed and logged in. If `gh` is not found, open a new terminal.
- Winget crashes on this machine; use official installers and verify them.
- PostgreSQL 18.7 from the EDB ZIP: `C:\dev\tools\postgresql-18.7`, data in
  `C:\dev\data\agent-run-observatory`. Localhost only, no Windows service: start it with `scripts/db.ps1`.
- Missing: Docker, WSL. Compose is tested only in GitHub Actions.
- Ask the user before installing software, using elevated permission or changing system settings.
- TypeScript stays on 6.0 because `typescript-eslint` does not support version 7 yet.

## Blockers

None.

## Next steps

1. Milestone 3: Python SDK (bounded queue, retries, `flush`, `close`, context managers, redaction) and
   the first example agent. The SDK must keep batches under 1 MB, 100 events and 5,000 events per run.
2. Before milestone 6 goes public: support the visitor address forwarded by the proxy in rate limits.

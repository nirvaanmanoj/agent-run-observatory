# Project Status

Last updated: 2026-12-27

## What this is

Agent Run Observatory (temporary name) records AI agent runs through a Python SDK, checks them against
defined success criteria with deterministic rules, and shows the results in a web dashboard.

## Where we are

**Milestones 0 and 1 are complete and verified in CI.** Milestone 2 has not started.

- Milestone 1 added: FastAPI app, settings, connection recovery, first migration, Compose, CI jobs
- Not started: milestones 2-10 (accounts, ingestion, SDK, evaluators, dashboard and so on)
- Deployment: none, no URLs

Database: `users`, `projects` (tables only, no endpoints). Full design in `docs/ARCHITECTURE.md`.
API: `GET /api/v1/health` (never touches the database), `GET /api/v1/health/ready`.
Environment variables: `DATABASE_URL`, `TEST_DATABASE_URL`, `COMPOSE_DB_PASSWORD` (Compose only),
`POSTGRES_ADMIN_PASSWORD` (local administrator, unused by the app).

## Important files

- `docs/PROJECT_PLAN.md`: milestones, benchmark, hosting
- `docs/ARCHITECTURE.md`: schema, API, SDK and login session design
- `docs/ENGINEERING_DECISIONS.md`: choices and trade-offs
- `docs/DEVELOPMENT.md`: setup and daily commands
- `backend/app`: `main.py`, `config.py`, `db.py`, `models.py`, `migrate.py`, `migrations/`
- `sdk/src/agent_run_observatory`, `frontend/src`: empty packages with smoke tests
- `scripts/db.ps1`: start and stop local PostgreSQL. `compose.yaml`: database and backend
- `.github/workflows/ci.yml`: lint, tests, frontend build, Compose recovery and persistence test

## Tests

Passing locally and in CI on 2026-12-27: backend (11), SDK (1), frontend (1), all linting, type check, build.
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

1. Get the user's go-ahead for milestone 2, including its new Python packages (password hashing).
2. Milestone 2: accounts and login sessions, projects, API keys, trace ingestion and retrieval.

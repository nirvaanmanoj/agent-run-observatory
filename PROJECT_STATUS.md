# Project Status

Last updated: 2026-12-27

## What this is

Agent Run Observatory (temporary name) records AI agent runs through a Python SDK, checks them against
defined success criteria with deterministic rules, and shows the results in a web dashboard.

## Where we are

**Milestones 0 to 5 are complete and verified in CI.** Milestone 6 has not started. **Wait for the user's
approval before starting it.** Five milestones remain (6-10).

- Built: accounts and login sessions, projects, API keys, trace ingestion, listing and reading runs,
  the Python SDK, one example agent, versioned success criteria, deterministic evaluation with history,
  the dashboard (login, projects, API keys, overview, run explorer, trace view)
- Not started: milestones 6-10 ( deployment, benchmark and so on)
- Deployment: none, no URLs

Database: `users`, `sessions`, `refresh_tokens`, `projects`, `api_keys`, `runs`, `events`,
`criteria`, `evaluations`, `findings`. Migrations 0001-0005. Planned tables are in `docs/ARCHITECTURE.md`.

API under `/api/v1`: `/health`, `/health/ready`, `/auth/{register,login,refresh,logout,me}`,
`/projects`, `/projects/{id}/api-keys`, `/projects/{id}/runs`,
`/projects/{id}/criteria`, `/projects/{id}/runs/{run_id}/evaluations`,
`/projects/{id}/analytics/overview`, and for the SDK `POST /runs`,
`/runs/{id}/events`, `/runs/{id}/finish`.

Environment variables: `DATABASE_URL`, `SECRET_KEY`, `ENVIRONMENT`, `ALLOWED_ORIGINS`,
`TEST_DATABASE_URL`, `COMPOSE_DB_PASSWORD` (Compose only), `POSTGRES_ADMIN_PASSWORD` (unused by the app). For the SDK: `ARO_API_KEY`, `ARO_URL`.

## Important files

- `docs/PROJECT_PLAN.md`: milestones, benchmark, hosting
- `docs/ARCHITECTURE.md`: schema, API, SDK and login session design
- `docs/ENGINEERING_DECISIONS.md`: choices and trade-offs
- `docs/DEVELOPMENT.md`: setup and daily commands
- `backend/app`: `main.py`, `config.py`, `db.py`, `models.py`, `migrations/`; `auth.py`, `security.py`,
  `rate_limit.py`; `dependencies.py` (who may call what); `projects.py`; `runs.py`, `redaction.py`
- `backend/app/evaluation`: the pure engine: `trace.py`, `criteria.py`, `rules.py`, `engine.py` (verdict
  policy, `ENGINE_VERSION`: raise it when results could change). `backend/app/evaluations.py` stores results
- `sdk/src/agent_run_observatory`: `_client.py` (queue, sender thread, retries), `_run.py` (runs, steps,
  `@tool`), `_values.py`, `_transport.py`, `_redaction.py` (must be identical to the backend's copy)
- `examples/repair_agent`: agent that fixes a real bug, with its `criteria.json`. `examples/local.py`: create a key, print a trace and verdict
- `backend/app/analytics.py`: totals for the overview page
- `frontend/src`: `api.ts` (session, refresh, retries), `router.tsx`, `trace.ts`, `types.ts` (must match the
  API), `ui.tsx`, `pages/`; `testServer.ts` fakes the API in tests
- `scripts/db.ps1`: start and stop local PostgreSQL. `compose.yaml`: database and backend
- `.github/workflows/ci.yml`: lint, tests, frontend build, Compose recovery and persistence test

## Tests

Passing locally and in CI on 2026-12-27: backend (266, including the SDK and example agent against the
real API), SDK (56, on Python 3.11 and 3.13), frontend (19), all linting, type check, build.
SDK tests must not assume how events are split into batches, because that depends on thread timing.
CI also checks that Compose recovers from a database restart and keeps its data. Checked by hand: one running app process recovered from a database stop, restart and crash.

The dashboard was also checked by hand-written script in real Chrome against the real backend: waking up, login,
several tabs refreshing at once, logout, phone width, dark mode. That script is not in the repository;
milestone 9 adds proper end-to-end tests.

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

1. Milestone 6, after the user approves it: first public deployment (see `docs/PROJECT_PLAN.md`). The user
   must create Neon, Render and Cloudflare accounts. Check the free-tier limits again first.
2. Before milestone 6 goes public: support the visitor address forwarded by the proxy in rate limits.
3. Before milestone 6: limit the stored bytes per run. 5,000 events with 16,000-character fields could
   exceed the memory of a 512 MB server when a run is read or evaluated.

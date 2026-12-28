# Project Status

Last updated: 2026-12-29

## What this is

Agent Run Observatory (temporary name) records AI agent runs through a Python SDK, checks them against
defined success criteria with deterministic rules, and shows the results in a web dashboard.

## Where we are

**Milestones 0 to 9 are complete, and the documentation part of milestone 10.** The site is public.

- Built: accounts and login sessions, projects, API keys, trace ingestion, listing and reading runs,
  the Python SDK, one example agent, versioned success criteria, deterministic evaluation with history,
  the dashboard (login, projects, API keys, overview, run explorer, trace view), two demo agents with eight
  tasks, the public demo at `/demo`, the benchmark with published results, a chart
  of verdicts by day, benchmark pages, end-to-end browser tests, a security review with fixes
- Not started: the optional LLM mode. The user must choose an option first, because it can cost money
- Live site: https://agent-run-observatory-998.pages.dev (the address without `-998` is someone else's project)
- Live backend: https://agent-run-observatory-api.onrender.com. Blueprint on Render, database on Neon

Database: `users`, `sessions`, `refresh_tokens`, `projects`, `api_keys`, `runs`, `events`,
`criteria`, `evaluations`, `findings`, `benchmarks`. Migrations 0001-0007.

API under `/api/v1`: `/health`, `/health/ready`, `/auth/{register,login,refresh,logout,me}`,
`/projects`, `/projects/{id}/api-keys`, `/projects/{id}/runs`,
`/projects/{id}/criteria`, `/projects/{id}/runs/{run_id}/evaluations`,
`/projects/{id}/analytics/{overview,daily}`, `/projects/{id}/benchmarks`, `/public/demo/{choices,runs}`, and for the SDK `POST /runs`,
`/runs/{id}/events`, `/runs/{id}/finish`.

Environment variables: `DATABASE_URL`, `SECRET_KEY`, `ENVIRONMENT`, `ALLOWED_ORIGINS`,
`TEST_DATABASE_URL`, `PROXY_SECRET`, `REGISTRATION_OPEN`, `COMPOSE_DB_PASSWORD` (Compose only), `POSTGRES_ADMIN_PASSWORD` (unused by the app). For the SDK: `ARO_API_KEY`, `ARO_URL`.

## Important files

- `README.md`: quick start. `sdk/README.md`: SDK guide; a test runs its code, so keep exactly two Python blocks
- `docs/PROJECT_PLAN.md`: milestones, benchmark, hosting
- `docs/ARCHITECTURE.md`: schema, API, SDK and login session design
- `docs/ENGINEERING_DECISIONS.md`: choices and trade-offs
- `docs/SECURITY.md`: review results and accepted risks
- `docs/DEPLOYMENT.md`: hosting setup. `render.yaml`: backend. `frontend/functions/api/[[path]].ts`: forwarder
  on Cloudflare. `frontend/public/_headers`: security headers
- `docs/DEVELOPMENT.md`: setup and daily commands
- `backend/app`: `main.py`, `config.py`, `db.py`, `models.py`, `migrations/`; `auth.py`, `security.py`,
  `rate_limit.py`; `dependencies.py` (who may call what); `projects.py`; `runs.py`, `redaction.py`
- `backend/app/evaluation`: the pure engine: `trace.py`, `criteria.py`, `rules.py`, `engine.py` (verdict
  policy, `ENGINE_VERSION`: raise it when results could change). `backend/app/evaluations.py` stores results
- `backend/app/demo`: `tasks.py`, `agents.py`, `workspace.py` (tools), `routes.py` (public demo)
- `benchmark`: `runner.py`, `checker.py` (independent, right answers by hand), `report.py`, `results/` (generated)
- `sdk/src/agent_run_observatory`: `_client.py` (queue, sender thread, retries), `_run.py` (runs, steps,
  `@tool`), `_values.py`, `_transport.py`, `_redaction.py` (must be identical to the backend's copy)
- `examples/repair_agent`: agent that fixes a real bug, with its `criteria.json`. `examples/local.py`: create a key, print a trace and verdict
- `backend/app/storage.py`: storage limits
- `backend/app/analytics.py`: totals for the overview page. `backend/app/benchmarks.py`: comparisons
- `frontend/src`: `charts.tsx` (the only Recharts code), `ChartCard.tsx`, `chartData.ts`, `api.ts` (session, refresh, retries), `router.tsx`, `trace.ts`, `types.ts` (must match the
  API), `ui.tsx`, `pages/`; `testServer.ts` fakes the API in tests
- `frontend/e2e`: browser tests, and `server.mjs`, which stands in for Cloudflare. Settings in `playwright.config.mjs`
- `scripts/db.ps1`: start and stop local PostgreSQL. `compose.yaml`: database and backend
- `.github/workflows/ci.yml`: lint, tests, frontend build, Compose recovery and persistence test

## Tests

Passing locally and in CI on 2026-12-29: backend (324, including the SDK and example agent against the
real API), SDK (57, on Python 3.11 and 3.13), frontend (28), browser tests (4), all linting, type check, build.
SDK tests must not assume how events are split into batches, because that depends on thread timing.
CI also checks that Compose recovers from a database restart and keeps its data. Checked by hand: one running app process recovered from a database stop, restart and crash.

Browser tests and backend tests share the test database, so never run them at the same time.
Waking up a sleeping server and dark mode were checked in Chrome by hand, not by the browser tests.

Checked on the live site on 2026-12-28: login and the trace view on a laptop and a phone (by the user), a trace
sent by the SDK, the run still there after a redeploy, security headers, refusal of other origins, and the
address limit (60 a minute) through the site and directly, also with forged addresses. After 19 idle
minutes the backend first answered 502 and was ready after 29 seconds (measured once).

The README's Windows steps were followed in a fresh clone on 2026-12-29, up to a verified run of the example
agent. PostgreSQL was already installed, so its installation steps were not repeated.

Known warning: Starlette deprecates `httpx` in its test client in favour of `httpx2`. Harmless for now.

## Repository

- Folder: `C:\dev\agent-run-observatory`. The old OneDrive copy is a frozen backup; do not edit it.
- GitHub: https://github.com/nirvaanmanoj/agent-run-observatory (public), branch `main`
- License: MIT. `sdk/LICENSE` is a copy, so that the installed SDK includes it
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

1. The optional LLM mode, only if the user chooses it. It may explain findings but never decides a verdict.
2. Before inviting many users: password reset, email check and account deletion.

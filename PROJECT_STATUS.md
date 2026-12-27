# Project Status

Last updated: 2026-12-27

## What this is

Agent Run Observatory (temporary name) records AI agent runs through a Python SDK, checks them against
defined success criteria with deterministic rules, and shows the results in a web dashboard.

## Where we are

**Milestone 0 (repository and CI skeleton) is complete.** Milestone 1 has not started.

- Built: folder skeleton, linting, one smoke test per package, CI
- Product features implemented: none. Milestones 1-10 are not started.
- Deployment: none, no URLs. Environment variables: none yet. Database and API: designed, not built.

## Important files

- `docs/PROJECT_PLAN.md`: milestones, benchmark, hosting
- `docs/ARCHITECTURE.md`: schema, API, SDK and login session design
- `docs/ENGINEERING_DECISIONS.md`: choices and trade-offs
- `backend/app`, `sdk/src/agent_run_observatory`, `frontend/src`: empty packages with smoke tests
- `.github/workflows/ci.yml`: lint, tests and frontend build

## Tests

Passing locally and in GitHub Actions on 2026-12-27: Ruff lint and format, backend (1), SDK (1, on
Python 3.11 and 3.13), frontend (1), ESLint, type check, frontend build. Known failures: none.

## Repository

- Folder: `C:\dev\agent-run-observatory`. The old OneDrive copy is a frozen backup; do not edit it.
- GitHub: https://github.com/nirvaanmanoj/agent-run-observatory (public), branch `main`
- Commits must use the user's GitHub noreply email, set for this repository only.
- Latest commit: run `git log -1`

## Development machine

- Windows 11 Home 22H2, 8 GB RAM, Python 3.13.17, Node 26.13.1, Git 2.56.1
- GitHub CLI 2.108.0 is installed and logged in. If `gh` is not found, open a new terminal.
- Winget crashes on this machine; use official installers and verify them.
- Missing: PostgreSQL, Docker, WSL. Compose will be tested in GitHub Actions.
- TypeScript stays on 6.0 because `typescript-eslint` does not support version 7 yet.

## Blockers

None.

## Next steps

1. Tell the user before installing PostgreSQL locally, then install it.
2. Milestone 1: FastAPI app, database connection with recovery, first Alembic migration, health checks,
   Docker Compose, and a PostgreSQL service in CI.

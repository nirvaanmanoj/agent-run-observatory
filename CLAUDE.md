# Agent Run Observatory: Instructions for Claude Code

**At the beginning of EVERY Claude Code session, read `PROJECT_STATUS.md` before doing anything else.**

## Resuming work

1. Read this file, then `PROJECT_STATUS.md`.
2. Run `git status` and `git log -1`.
3. Find the next unfinished task in `PROJECT_STATUS.md` and continue from there.

Do not re-explore the codebase or repeat finished work. If the status file and the code disagree,
trust the code and correct the status file.

## Project

The name is temporary. The user will choose a product name before the SDK is published.

Agent Run Observatory records what AI agents do and checks whether they achieved their goal.
Core principle: **an agent claiming success does not mean the task succeeded.**
Core evaluation is deterministic. An LLM may explain findings but never decides a verdict.

- Milestones, benchmark and hosting: `docs/PROJECT_PLAN.md`
- System design, schema and API: `docs/ARCHITECTURE.md`
- Choices and trade-offs: `docs/ENGINEERING_DECISIONS.md`
- Setup and daily commands: `docs/DEVELOPMENT.md`

Update these when a decision changes. They must never present planned work as finished.

- Backend: Python, FastAPI, Pydantic, SQLAlchemy, Alembic, PostgreSQL
- Frontend: React, TypeScript, Tailwind CSS, Recharts
- SDK: lightweight Python package with minimal dependencies
- Tests: Pytest, Vitest, Playwright

Explain the trade-off and get agreement before changing the stack. No microservices, Kubernetes,
LangGraph or speculative abstractions.

## Working with the user

- The user is a second-year CS student (AI/ML) with beginner-to-intermediate Python who wants to
  learn. Explain new concepts and important decisions, not every line.
- Work in small milestones: explain what and why, implement, test, fix, update
  `PROJECT_STATUS.md`, commit, push, then summarise what is done and what is next.
- Daily development is native Windows (8 GB RAM). Never require Docker Desktop.
- Give exact instructions when the user must do something.
- Ask before: installing software that significantly affects the system, destructive commands,
  paid resources, account-level changes, or publishing anything private.
- Diagnose failures before retrying. Never report a test, push or deployment as successful
  without checking it.

## Code conventions

- Python: type hints on public functions, small functions, synchronous SQLAlchemy.
- Evaluators are pure functions with no database or network access.
- The SDK must never raise its own errors into the host agent.
- Events, evaluations and criteria versions are append-only. Order events by `sequence`, not time.
- Database schema changes go through Alembic migrations.
- TypeScript strict mode. The dashboard shows only data from the API, never hardcoded numbers.

## Testing

- New behaviour needs tests. Run the relevant ones before every commit.
- Each evaluator needs cases that trigger it and cases that must not.
- Database tests run against PostgreSQL, not SQLite.
- Test that one project cannot read another project's data, on every project route.
- Never fabricate or hand-edit benchmark results. Publish only generated ones.

## Git

Routine commits and pushes are authorised. Commit and push after each tested milestone, using
conventional commit messages (`feat:`, `fix:`, `test:`, `docs:`, `chore:`).

Before each commit: inspect the diff, run the tests, check for secrets and generated files, and
stage only the intended changes.

Never force-push, rewrite remote history, delete branches or discard user changes without asking.

## Security

- Never commit secrets. Use `.env` locally and list names only in `.env.example`.
- Validate all API input and use parameterised queries.
- Check project ownership on every query for user data.
- Store API keys, refresh tokens and passwords only as hashes. Keep tokens out of `localStorage`.
- Follow "Login sessions" in `docs/ARCHITECTURE.md` for cookies, token rotation, reuse detection,
  CSRF and origin checks.
- Redact sensitive trace data in both the SDK and the backend.
- Never execute user-supplied code on the backend.
- Never return stack traces to clients.
- Do not claim a security property that is not implemented and tested.

## Keeping `PROJECT_STATUS.md` useful

Update it after each milestone or major decision. Keep it compact; it is not a second README.

# Project Status

Last updated: 2026-12-27

## What this is

AgentOps records AI agent runs through a Python SDK, checks them against defined success criteria
with deterministic rules, and shows the results in a web dashboard.

## Where we are

**Planning is complete and awaiting the user's approval. No application code exists.**

- Architecture, schema, API and milestones: `docs/PROJECT_PLAN.md` (all proposed, not built)
- Implemented: nothing yet
- In progress: nothing
- Not started: milestones 0-10
- Tests: none exist
- Deployment: none, no URLs
- Environment variables: none yet

## Repository

- Branch: `main`, local only. No GitHub remote yet.
- Latest commit: run `git log -1`

## Development machine (checked 2026-12-27)

- Windows 11 Home 22H2 (build 22621), 8 GB RAM
- Installed: Python 3.13.17, Node 26.13.1, npm 11.20.0, Git 2.56.1, winget
- Missing: GitHub CLI, Docker, WSL, PostgreSQL
- Virtualization is reported as disabled. Docker Desktop is not expected to run here, so Compose
  will be tested in GitHub Actions.

## Blockers (all need the user)

1. Approve or change `docs/PROJECT_PLAN.md`.
2. Agree to move the project out of OneDrive (proposed: `C:\dev\agentops`).
3. Install and log in to GitHub CLI.
4. Choose a public or private repository, and which email appears in commits.
5. Approve installing PostgreSQL locally (needed for milestone 1).

## Next steps

1. Resolve the blockers above.
2. Create the `agentops` GitHub repository and push.
3. Milestone 0: folder skeleton, linting, first GitHub Actions workflow.

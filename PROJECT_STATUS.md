# Project Status

Last updated: 2026-12-27

## What this is

AgentOps records AI agent runs through a Python SDK, checks them against defined success criteria
with deterministic rules, and shows the results in a web dashboard.

## Where we are

**Plan revision 2 is awaiting the user's explicit approval. No application code exists.**

- The user approved the overall architecture and milestone structure of revision 1 and asked for
  improvements. Revision 2 includes them.
- Milestones: `docs/PROJECT_PLAN.md`. Schema, API, SDK: `docs/ARCHITECTURE.md`.
  Decisions: `docs/ENGINEERING_DECISIONS.md`. All proposed, not built.
- Implemented: nothing. In progress: nothing. Not started: milestones 0-10.
- Tests: none exist. Deployment: none, no URLs. Environment variables: none yet.

## Repository

- Branch: `main`, local only. No GitHub remote yet.
- Latest commit: run `git log -1`

## Development machine (checked 2026-12-27)

- Windows 11 Home 22H2 (build 22621), 8 GB RAM
- Installed: Python 3.13.17, Node 26.13.1, npm 11.20.0, Git 2.56.1, winget
- Missing: GitHub CLI, PostgreSQL, Docker, WSL
- Daily development is native Windows with local PostgreSQL. Compose is tested in GitHub Actions.

## Blockers (all need the user)

1. Approve plan revision 2.
2. Choose a name: `agentops` and `agentops-sdk` are taken on PyPI, the first by a similar product.
3. Install and log in to GitHub CLI.
4. Choose a public or private repository, and which email appears in commits.
5. Agree to move the project out of OneDrive (proposed: a folder under `C:\dev`).

## Next steps

1. Resolve the blockers above.
2. Create the GitHub repository and push.
3. Milestone 0: folder skeleton, linting, first GitHub Actions workflow.
4. Milestone 1 needs PostgreSQL installed locally. Tell the user before installing it.

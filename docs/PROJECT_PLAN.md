# Agent Run Observatory: MVP Plan (revision 2)

Status: **approved 2026-12-27.** Progress is tracked in `../PROJECT_STATUS.md`.

"Agent Run Observatory" is a temporary working name.

System design: `ARCHITECTURE.md`. Reasons and trade-offs: `ENGINEERING_DECISIONS.md`.

## Milestones

Each ends with passing tests, an updated `PROJECT_STATUS.md`, a commit and a push.

| # | Milestone | Done when |
|---|---|---|
| 0 | Repository and CI skeleton | GitHub Actions passes on a push |
| 1 | Backend foundation and database | Migrations build an empty PostgreSQL database; the backend recovers after PostgreSQL restarts; Compose starts in CI |
| 2 | Accounts, projects, API keys, trace ingestion | Resending a batch creates no duplicates; events read back in sequence order; a revoked key fails; every project route rejects another user; tests cover cookie flags, token rotation, reuse detection (including two requests at once), CSRF and wrong or missing origins |
| 3 | SDK and first example agent | Tests cover a full queue, retries, `flush`, `close` and crashes; the agent finishes normally with the backend offline |
| 4 | Evaluation engine | All seven problem types have tests that trigger them and tests that do not; lost events never cause a false `unsupported`; re-evaluation keeps history |
| 5 | Dashboard: login, overview, run explorer, trace view | Every number comes from the API; no token is in `localStorage`; the waking-up state works |
| 6 | **First public deployment** | The full flow works from a phone on mobile data; a run survives a backend restart and redeploy; the cold start is handled |
| 7 | Demo agents and benchmark | Two agents run the same 8 tasks; verdicts and tool counts repeat exactly; results are checked independently |
| 8 | Analytics and benchmark comparison pages | Charts match results computed directly from the database |
| 9 | Hardening | End-to-end tests and a security review are complete, and problems found are fixed |
| 10 | Documentation and optional LLM mode | A new user can follow the README from a clean checkout |

Rate limits on login arrive with login in milestone 2. Address limits behind the proxy, storage limits and
data retention must be finished before milestone 6 goes public. The public demo arrives with its agents in
milestone 7.

## Benchmark

- **Tasks:** 8 fixed tasks, each starting from identical files. Both agents get the same tools and limits.
- **Flawed agent:** repeats calls, skips tests and claims success without evidence.
- **Improved agent:** checks its work. At least one task cannot be completed, so it must report failure
  honestly instead of scoring a guaranteed 100%.
- **Known limits, on purpose:** one task has checks that are too weak, so a wrong result passes them, and in
  another the flawed agent is right without showing proof. A benchmark that only flatters us would prove little.
- **Repetitions:** 5 per agent and task.

| Reported measure | Source |
|---|---|
| Actual completion rate | Independent checker |
| Claimed completion rate | Agent's reported status |
| Failures caught, failures missed, false alarms | Agent Run Observatory verdict compared with the checker |
| Execution time | Median of measured runs |
| Tool calls | Counted from traces |

## Local development

Windows 11 with 8 GB of RAM: Python virtual environment, locally installed PostgreSQL, Node.js.
Docker Desktop is not needed. Compose is provided and tested in GitHub Actions.

## Deployment and cost

Limits checked again 2026-12-28.

| Part | Choice | Free-tier limits that matter |
|---|---|---|
| Frontend and `/api` forwarding | Cloudflare Pages | 500 builds a month; 100,000 forwarded requests a day |
| Backend | Render free web service | Sleeps after 15 idle minutes, takes about a minute to wake; 750 hours a month |
| Database | Neon free plan | 1 GB storage, 100 compute-hours a month; sleeps after 5 idle minutes |

**Expected cost: $0 a month** while these free tiers last. The first upgrade worth paying for is an
always-on Render instance, advertised from $7 a month.

Alternatives considered: Render's free PostgreSQL expires after 30 days. Supabase pauses free projects
after about a week of low activity. Third-party sources report no dependable free tier for new
accounts on Fly.io, Railway or Koyeb. Vercel's free plan is for non-commercial use only.

## Accounts and keys

| Needed | When | Required? |
|---|---|---|
| GitHub | Milestone 0 | Yes |
| Neon, Render, Cloudflare | Milestone 6 | Yes |
| LLM provider API key | Milestone 10 | No, and usage may cost money |

## Main risks

| Risk | Response |
|---|---|
| The working name is descriptive, not distinctive | Choose a product name before publishing the SDK. `agentops` is taken on PyPI by a similar product |
| Free hosting changes or disappears | Portable container and PostgreSQL; the local demo always works |
| Slow first load | Waking-up state in the dashboard; SDK retries allow for it |
| Traces fill the database | Size limits, per-project limits and retention |
| Repeated calls are sometimes legitimate, such as polling | Thresholds are configurable per task; findings show their evidence |
| Secrets end up in traces | Redact twice, document the limits, allow capture to be turned off |
| Scope grows too large | Milestones 0-6 already form a complete product |

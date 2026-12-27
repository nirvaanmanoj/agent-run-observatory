# Architecture

Status: **proposed design. Nothing described here is built yet.**
Reasons for these choices are in `ENGINEERING_DECISIONS.md`.

## Overview

```
 Python agent + SDK                      Browser
   |                                        |
   |                                        v
   |                       Cloudflare Pages (one site address)
   |                         - React dashboard (static files)
   |                         - /api/* forwarded to the backend
   | HTTPS, project API key                 |
   v                                        v
 +-------------------------------------------------------+
 | FastAPI backend (one service, one instance)           |
 |  ingestion | queries | auth | evaluators | demo runner |
 +---------------------------+---------------------------+
                             v
                        PostgreSQL
```

## SDK

```
agent code -> redact and truncate -> bounded queue -> one sender thread -> backend
```

| Behaviour | Design |
|---|---|
| Queue | 1,000 events by default. When full, new events are dropped and counted; the agent never waits |
| Finishing a run | Uses a reserved slot, so a full queue cannot lose it. It reports the last sequence number and the dropped count |
| Retries | Exponential backoff with random jitter: 0.5 s doubling to 30 s, up to about 2 minutes per batch |
| What is retried | Connection errors, timeouts, 408, 429 (respecting `Retry-After`) and 5xx. Other 4xx errors are logged, not retried |
| `flush(timeout)` | Waits for queued events; returns `True` only if all were delivered |
| `close(timeout)` | Flushes, stops the thread and logs undelivered events. Safe to call twice. Default 10 s |
| Context managers | `with Client(...)` closes cleanly. `with client.run(...)` records an exception, then re-raises the agent's own error |
| Telemetry failure | Logged, never raised. A missing API key disables sending with a warning |

A cold backend can take longer to wake than the default 10-second close, so a very short script
could exit with events undelivered. The SDK logs this, and our examples use a longer timeout.

## Events

A trace is an append-only list of `step_started` and `step_finished` events. One pure function
turns events into the step tree used by both the dashboard and the evaluators.

- **Identity:** the SDK gives every event a UUID. `(run_id, event_id)` is unique, so a retry is
  ignored safely.
- **Order:** the SDK gives every event a per-run `sequence` number. `(run_id, sequence)` is unique,
  and this is the only ordering used. Timestamps are for display.
- **Durations:** measured with a monotonic clock, so system clock changes do not affect them.
- **Finished runs are immutable.** New events are rejected with 409; exact retries still succeed.
- **Gaps are visible.** Missing sequence numbers or dropped events mark the trace incomplete.

## Verdicts

| Verdict | Meaning |
|---|---|
| `verified` | Complete trace, all required evidence present, nothing contradicts it |
| `unsupported` | Success was claimed, but evidence is missing from a complete trace, or recorded evidence contradicts it |
| `failed` | The agent reported failure, crashed or timed out |
| `unverified` | No criteria exist, or an incomplete trace makes the result unknowable |

An incomplete trace is never `verified`, and missing evidence in one is never held against the
agent. Runs that stop sending events without finishing are shown as `abandoned`.

## Database

| Table | Purpose | Important constraints and indexes |
|---|---|---|
| `users` | Accounts | unique email |
| `refresh_sessions` | Login sessions, tokens stored hashed | unique token hash; `user_id` |
| `projects` | Ownership boundary, `is_demo` flag | `owner_id` |
| `api_keys` | Hashed keys with scope, last use, `revoked_at` | unique key hash; `project_id` |
| `runs` | Task, configuration, reported status, latest evaluation | `(project_id, started_at, id)`; `(project_id, task_key)`; `expires_at` |
| `events` | Append-only trace events | unique `(run_id, event_id)`; unique `(run_id, sequence)` |
| `criteria` | Success criteria; each edit adds a version | unique `(project_id, task_key, version)` |
| `evaluations` | Append-only results with evaluator version and criteria version | unique `(run_id, number)` |
| `findings` | Problems, with the events that prove them | `evaluation_id` |
| `benchmarks` | One comparison: configurations, repetitions, code version | `project_id` |

Benchmark runs are ordinary `runs` with a `benchmark_id` and an independent check result.
Alembic migrations are committed to Git, and CI applies them to an empty PostgreSQL database.

### Retention

| Data | Kept for |
|---|---|
| User project runs | 30 days (configurable) |
| Public demo runs | 7 days |
| Benchmark runs | Until the benchmark is deleted |

Deleting a run also deletes its events and evaluation history. Each new run registration removes
a small batch of expired runs, so no scheduler is needed. Limits on field size, events per run and
runs per project also protect the 1 GB database.

## API (under `/api/v1`)

| Endpoint | Access |
|---|---|
| `POST /runs`, `POST /runs/{id}/events`, `POST /runs/{id}/finish` | API key: `ingest` or `manage` |
| `PUT /projects/{id}/criteria/{task_key}` | Owner, or API key: `manage` |
| `GET /projects/{id}/runs`, `/runs/{run_id}`, `/analytics/...`, `/benchmarks` | Owner, or API key: `manage` |
| `POST` and `GET /projects/{id}/runs/{run_id}/evaluations` | Owner, or API key: `manage` |
| `/projects`, `/projects/{id}/api-keys` (create, list, revoke) | Owner |
| `/auth/register`, `/login`, `/refresh`, `/logout` | Public, rate limited |
| `/public/demo/...` (read), `POST /public/demo/runs` (scenario ID only) | Public, rate limited |
| `GET /health`, `GET /health/ready` | Public. Only `/health/ready` checks the database |

## Failure handling

| Situation | Behaviour |
|---|---|
| Backend asleep | The dashboard shows "Waking up the server" and retries for about 2 minutes, then shows an error with a retry button |
| Database asleep or connection dropped | Connections are tested before use and replaced; initial connection is retried with backoff |
| Database unavailable | 503 with a safe message; the SDK retries |
| Request fails midway | The transaction rolls back. Only idempotent requests are retried automatically |

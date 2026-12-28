# Architecture

Status: **built.** Built: health checks, login sessions, projects, API keys, trace ingestion,
listing and reading runs, the SDK, one example agent, criteria, evaluations, the dashboard, the public demo and
the benchmark, with charts of both.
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
agent's thread:   copy and redact -> number -> bounded queue      never waits, never raises
sender thread:    register run -> send batches -> finish run      retries for a limited time
```

It uses only Python's standard library.

| Behaviour | Design |
|---|---|
| Queue | 1,000 events or 20 MB, and 100 waiting runs. When full, new events are dropped and counted; the agent never waits |
| Numbering | Every event gets a sequence number, even one that is dropped, so the gap is visible |
| Finishing a run | Stored with the run, not in the queue, so a full queue cannot lose it. It reports the last sequence number and the dropped count |
| Retries | Exponential backoff with random jitter: 0.5 s doubling to 30 s, up to about 2 minutes per batch |
| What is retried | Connection errors, timeouts, 408, 429 (respecting `Retry-After`) and 5xx. Other 4xx errors are logged, not retried |
| Retries used up | That batch is counted as dropped, and later events are still sent. The trace is then incomplete |
| `flush(timeout)` | Waits for the queue to empty; `True` only if nothing was lost since the previous flush |
| `close(timeout)` | Flushes, stops the thread and logs undelivered events. Safe to call twice. Default 10 s. Runs automatically when the program exits |
| Steps | `run.step`, `run.tool` and `run.model` nest automatically, per thread and per asyncio task. `@tool` records a function's calls |
| Reported status | Leaving the run's block normally claims success; an exception or `run.fail(reason)` reports failure |
| Context managers | `with Client(...)` closes cleanly. `with client.run(...)` records an exception, then re-raises the agent's own error |
| Telemetry failure | Logged, never raised. A missing, malformed or refused API key stops recording with one warning |
| Redirects | Never followed, because that could send the API key to another server |

A cold backend can take longer to wake than the default 10-second close, so a very short script
could exit with events undelivered. The SDK logs this, and our examples use a longer timeout.

## Events

A trace is an append-only list of `step_started` and `step_finished` events. One pure function
(`evaluation/trace.py`) pairs them into steps and lists the gaps for the evaluators.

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
| `failed` | The agent reported failure (which includes a crash the SDK saw), or exceeded its time limit |
| `unverified` | No criteria require proof, the run never reported a result, or the proof is lost or unreadable |

An incomplete trace is never `verified`, and missing evidence in one is never held against the
agent. Runs that stop sending events without finishing are shown as `abandoned`. If evaluated, they are
`unverified`: silence does not show whether the agent or only its connection stopped.

## Evaluation

```
trace + criteria -> rules (independent functions) -> findings -> one verdict function
```

`backend/app/evaluation` has no database, network or clock access. Each rule returns findings with a
message, the events that support it, and an *effect*. Only the effects decide the verdict, so a new rule
is one function added to `RULES`.

| Rule | Reports | Effect |
|---|---|---|
| `incomplete_trace` | Sequence gaps, dropped events, no final result | unknown |
| `missing_evidence` | Required proof is absent, or older than the last change | unproven; unknown if events are missing or the value is unreadable |
| `contradicting_evidence` | The last relevant result is negative | contradicts; unknown if later events are missing |
| `missing_step`, `wrong_order` | Expected steps did not succeed, or not in order | unproven; unknown if events are missing |
| `too_slow` | Time limit exceeded | too slow |
| `tool_failure`, `repeated_calls`, `loop`, `too_many_calls` | How well the agent worked | none |
| `unsupported_claim`, `unexpected_failure_report` | The claim and the evidence disagree; added after the verdict | none |

The first matching line gives the verdict:

1. No result reported: `unverified`
2. The agent reported failure: `failed`
3. Too slow: `failed`
4. Contradicted, or unproven in a complete trace: `unsupported`
5. Incomplete trace, no proof required, or proof unknown: `unverified`
6. Otherwise: `verified`

### Criteria

Criteria belong to a project and a `task_key`. Unknown fields are rejected, so a typo cannot silently
disable a check. Example: `examples/repair_agent/criteria.json`.

| Field | Meaning |
|---|---|
| `expected_steps`, `in_order` | Steps that must succeed (`name`, `min_count`), optionally in this order |
| `evidence` | The last run of `step`, after the last run of `after`, must pass `check` |
| `check` | `path` into the output, and one of `equals`, `contains`, `at_least`, `at_most` |
| `max_duration_ms` | Time limit |
| `max_tool_calls`, `max_identical_calls`, `max_loop_cycles` | Defaults 200, 2 and 2 |
| `state_changing_tools` | A repeat after one of these is reasonable. If empty, any different call counts |
| `may_repeat` | Tools that may repeat freely, such as polling |

### History

`finish` evaluates the run after saving it, so an evaluator error cannot lose the run. The SDK is not
told the verdict. Editing criteria adds a version and changes no old result. `POST .../evaluations`
evaluates again with the current criteria and adds a row only if something changed.

## Database

| Table | Purpose | Important constraints and indexes |
|---|---|---|
| `users` | Accounts | unique email |
| `sessions` | One login on one browser: absolute expiry, `revoked_at`, reason | `user_id` |
| `refresh_tokens` | Every refresh token issued in a session, stored hashed, with `used_at` | unique token hash; `session_id` |
| `projects` | Ownership boundary, `is_demo` flag | `owner_id` |
| `api_keys` | Hashed keys with scope, last use, `revoked_at` | unique key hash; `project_id` |
| `runs` | Task, configuration, reported status, latest evaluation | `(project_id, started_at, id)`; `(project_id, task_key)`; `expires_at` |
| `events` | Append-only trace events | unique `(run_id, event_id)`; unique `(run_id, sequence)` |
| `criteria` | Success criteria; each edit adds a version | unique `(project_id, task_key, version)` |
| `evaluations` | Append-only results with evaluator version and criteria version | unique `(run_id, number)` |
| `findings` | Problems, with the events that prove them | `evaluation_id` |
| `benchmarks` | One comparison: code version, environment, time | `project_id` |

Benchmark runs are ordinary `runs` with a `benchmark_id` and `completed`, the independent check result. A database
constraint requires both or neither. No totals are stored: they are counted from the runs on every request.
Alembic migrations are committed to Git, and CI applies them to an empty PostgreSQL database.

### Limits

| Limit | Value |
|---|---|
| Request body | 1 MB |
| Events | 100 per batch, 5,000 per run |
| Stored data | 3 MB of events per run; 50 MB per user, including criteria and evaluations. At 700 MB in total the server accepts no new data |
| Text or JSON field | 16,000 characters; longer values are shortened, not rejected |
| Projects, active keys, stored runs, benchmarks | 20 per user, 20 per project, 2,000 per project, 50 per project |
| Criteria | 200 versions per project, 30,000 characters each |
| Evaluations | 20 per run, 150 findings each. Findings that affect the verdict come first and are never cut |
| Requests | API key: 600 a minute. Logged-in user: 300 a minute. Auth routes: 60 a minute per address. Evaluating again: 60 a minute per user |
| Login attempts | 10 per 15 minutes for one address and email |
| Registration | 10 an hour per address |
| Public demo | 20 runs per 10 minutes and 120 requests a minute per address; 500 runs an hour in total |

A run that reaches its limit refuses further events but can still finish, so its trace is shown as incomplete.
An IPv6 address counts as its /64 block.

### Retention

| Data | Kept for |
|---|---|
| User project runs | 30 days (configurable) |
| Public demo runs | 7 days, and only the newest 200 |
| Benchmark runs | Until the benchmark is deleted |

Deleting a run also deletes its events and evaluation history. Each new run registration removes
a small batch of expired runs, so no scheduler is needed. Limits on field size, events per run and
runs per project also protect the 1 GB database.

## API (under `/api/v1`)

| Endpoint | Access |
|---|---|
| `POST /runs`, `POST /runs/{id}/events`, `POST /runs/{id}/finish` | API key: `ingest` or `manage` |
| `GET /projects/{id}/criteria`; `GET` (all versions) and `PUT /projects/{id}/criteria/{task_key}` | Owner, or API key: `manage` |
| `GET /projects/{id}/runs`, `/runs/{run_id}`, `/analytics/overview`, `/analytics/daily` | Owner, or API key: `manage` |
| `POST` and `GET /projects/{id}/runs/{run_id}/evaluations` | Owner, or API key: `manage` |
| `/projects/{id}/benchmarks` (create, list), `/benchmarks/{benchmark_id}` (read, delete) | Owner, or API key: `manage` |
| `/projects`, `/projects/{id}/api-keys` (create, list, revoke) | Owner |
| `/auth/register`, `/login`, `/refresh`, `/logout` | Public, rate limited |
| `GET /public/demo/choices`, `/runs`, `/runs/{id}`, `/runs/{id}/evaluations`; `POST /public/demo/runs` (one of the listed tasks and agents) | Public, rate limited |
| `GET /health`, `GET /health/ready` | Public. Only `/health/ready` checks the database |

## Demo and benchmark

`backend/app/demo` holds eight fixed tasks and two scripted agents. Both get the same tools and the same
ideas in the same order, so only their habits differ: one checks its work, the other does not. Files are kept
in memory: no disk, processes or network, and nothing from a visitor except the choice of task and agent.

- **Public demo:** the agent runs inside the server. Its trace then goes through the same functions as one from
  the SDK, so redaction, limits and evaluation are the same. It belongs to a fixed project whose owner cannot log in.
- **Benchmark** (`benchmark/`): runs the same agents through the real SDK and API. `checker.py` compares the final
  files with answers worked out by hand, and never sees the agents' checks or the verdict.

## Login sessions

The dashboard uses two tokens:

| Token | Lifetime | Where it lives | Used for |
|---|---|---|---|
| Access token | 15 minutes | JavaScript memory only | `Authorization` header on API calls |
| Refresh token | 7 days unused, 30 days in total | Cookie that scripts cannot read | Only `/auth/refresh` and `/auth/logout` |

**Cookie:** `__Host-refresh` with `HttpOnly; Secure; SameSite=Strict; Path=/` and no `Domain`. Local
development over HTTP uses a different cookie name without the prefix. The backend refuses to start
in production mode with insecure cookie settings.

**Rotation:** each refresh token works once. In one transaction, the backend marks it used and issues
its replacement. If two requests race, only one can succeed. Rotation never extends the 30-day limit.

**Reuse detection:** if a used token appears again, someone may have copied it. The backend revokes the
whole session, clears the cookie, records a security event and returns 401. The revocation is
committed even though the request fails. Access tokens carry the session ID, which is checked on every
request, so revocation and logout take effect immediately.

**Avoiding false alarms:** browser tabs share a lock so only one refreshes at a time. The dashboard
waits for `/health/ready` before refreshing, so the token is not used up on a sleeping server, and never retries a refresh automatically. If a response is
lost, the user may have to log in again.

**CSRF and origin checks:** these apply to every `/auth/*` POST, before any token is read:

1. `Origin` must exactly match an allowed scheme, host and port. Missing, `null` and wildcard origins
   are rejected.
2. A custom `X-Requested-With` header and a JSON body type are required, which other sites cannot send
   without permission from CORS.
3. `SameSite=Strict` stops the browser attaching the cookie to requests from other sites.

All other private routes ignore cookies and require the `Authorization` header, which another site
cannot make a browser add. The Cloudflare forwarder passes `Origin` through unchanged. Auth responses
are sent with `Cache-Control: no-store`. SDK routes use API keys, never cookies, so they need no
origin check.

## Dashboard

React without a router or data library. `api.ts` holds the session and sends every request, `router.tsx`
reads the address, `trace.ts` turns events into rows, and `pages/` has one file per page.

| Behaviour | Design |
|---|---|
| Numbers | All counted by the API; the overview uses only each run's latest evaluation |
| Reads | Retried on connection errors, 502, 503 and 504 for up to 2 minutes, with a "waking up" message |
| Writes | Sent once. If the reply is lost, the user is told to check. A 401 is retried after one refresh, because nothing happened |
| Filters and pages | Kept in the address, so Back, reload and bookmarks work |
| Trace data | Always shown as text, never as HTML. Lost events appear as gaps |
| Charts | `charts.tsx` is the only file that uses Recharts, and loads when first needed. Every chart has a table with the same numbers, also shown if the chart cannot load |
| States | Each has a symbol and a word, so colour is never the only signal |

## Failure handling

| Situation | Behaviour |
|---|---|
| Backend asleep | The dashboard shows "Waking up the server" and retries for about 2 minutes, then shows an error with a retry button |
| Database asleep or connection dropped | Connections are tested before use and replaced; initial connection is retried with backoff |
| Database unavailable | 503 with a safe message; the SDK retries |
| Request fails midway | The transaction rolls back. Only idempotent requests are retried automatically |

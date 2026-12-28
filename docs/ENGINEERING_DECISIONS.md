# Engineering Decisions

Each entry records the choice, the
reason and the cost.

## Evaluation

**1. Store the agent's claim and our verdict separately.** This is the point of the product. The
success rate counts `verified` runs only, with the `unverified` count beside it.

**2. Evaluators are pure functions.** A trace and criteria go in; findings come out. They are easy
to test and always give the same answer. An LLM may explain a finding but never sets a verdict.
The planned optional LLM explanations were dropped: findings are already in plain English, and it would add
cost and send users' trace data to another company.

**3. Never blame the agent for lost telemetry.** A bounded queue can drop events. Without gap
detection, a dropped "tests passed" event would look like a false success claim. Sequence numbers
expose the gap, and the verdict becomes `unverified`.

**4. Evaluations and criteria are append-only.** Re-evaluating adds a row, and editing criteria adds
a version. Old verdicts stay explainable. The cost is extra storage, limited by retention.

**4a. Rules state effects; one function decides the verdict.** Rules stay independent and the policy is
readable in one place. The cost is that a rule cannot invent a new kind of verdict on its own.

**4b. Loops, repeats and tool failures do not change the verdict.** They show how well the agent worked,
not whether it succeeded. An agent that wastes calls but proves its result is still `verified`.

**4c. Unreadable is not the same as wrong.** A redacted, shortened or uncaptured value gives `unverified`.
Calls whose content we cannot see are never counted as repeats.

**4d. A silent run is `unverified`, not `failed`.** This changes the first plan. A crash the SDK sees is
reported as `failed`, but silence may only mean a lost connection.

**4e. Repeats and loops are not joined across gaps.** Lost events may have been the reason for repeating.
The cost is that some real loops in incomplete traces go unreported.

## Data collection

**5. Drop events when the queue is full, rather than block.** The host agent matters more than its
telemetry. The loss is counted and shown.

**5a. Each run has its own small queue inside one shared limit.** Finishing is a flag on the run, not a
queue item. A single shared queue would need reserved places, and one busy run could delay the others.

**5b. Clean and copy values in the agent's thread.** The agent may change a list after recording it, so
copying later would store the wrong value. The work is limited: at most 5,000 nested values and 64,000
characters of any text are examined.

**5c. Count doubtful deliveries as lost.** If retries run out after a lost reply, the backend may already
have the events. The SDK still reports them as dropped. A trace wrongly marked incomplete is safer than
one wrongly marked complete.

**5d. New threads start without a parent step.** Python does not pass the current step to new threads, so
their steps appear at the top level. Asyncio tasks do keep it.

**5e. Standard library only.** The SDK runs inside other people's agents, where every extra package could
conflict with theirs. The cost is writing our own small retry loop and opening a connection per request.

**6. One `events` table instead of events plus a steps table.** This avoids storing payloads twice in
a 1 GB database. The cost is rebuilding the step tree on each read, which the per-run event limit
keeps small.

**7. Redact in the SDK and again in the backend.** Pattern matching reduces risk but cannot catch
every secret. Both use identical copies of one file, and a test fails if they differ. For
sensitive work, `Client(capture_content=False)` records steps and timing but no inputs, outputs, answers
or error messages. Evaluation then has less evidence to work with.

**7a. Shorten large values rather than reject them.** Refusing a batch because one output is long would
lose the other events and make the trace incomplete. Redaction runs before shortening, so a cut can
never leave part of a secret unrecognised.

## Security

**8. Passwords are hashed with Argon2id** using a maintained library.

**9. Short-lived access token in memory, refresh token in a cookie.** The access token lasts 15
minutes and is held only in JavaScript memory. The refresh token is in an `HttpOnly`, `Secure`,
`SameSite=Strict` cookie that scripts cannot read. Nothing is kept in `localStorage`. See "Login
sessions" in `ARCHITECTURE.md`.

**9a. Refresh tokens work once, and reuse ends the session.** A stolen token is therefore noticed when
either side uses it a second time. We allow no grace period, because that would also give a thief one.
The cost is an occasional extra login after a lost network response.

**9b. Several CSRF defences, not just `SameSite`.** Exact origin checks and a required custom header
still protect the user if one layer is misconfigured or a browser behaves differently.

**9c. The session is checked on every request.** This costs one indexed lookup, but logout and theft
detection work immediately instead of up to 15 minutes later.

**10. The dashboard and API share one site address.** This replaces the first plan's "tokens instead
of cookies". Browsers often block cookies between different sites, so a small Cloudflare Pages
Function forwards `/api/*` to the backend. It uses the hosting we already chose, within its free
allowance of 100,000 requests a day. Vite does the same job locally. CORS stays closed except for
an explicit list of allowed origins.

**11. API keys are random, stored as hashes and shown once.** A project can have several active keys.
To rotate: create a new key, switch to it, revoke the old one. Revocation applies to the next request.

**12. Agents use an `ingest` key that can only send traces.** It cannot read data or change success
criteria, so an agent cannot weaken its own grading. Benchmark tooling uses a `manage` key.

**13. Ownership is checked in one shared place.** Every project route uses the same check and returns
404 for someone else's data, which avoids revealing that it exists. A test covers every such route.

**14. Demo data has its own project and its own routes.** Public routes never accept a project ID, so
they cannot be pointed at user data. Visitors choose a fixed scenario and cannot submit text or code.

**14a. The demo runs live, but in memory.** Replaying recorded traces would be simpler, but would not show the
system working. The agents use no files, processes or AI model, so a run takes milliseconds and is safe on a
small server.

**15. Rate limits are kept in memory.** This suits one instance and avoids Redis. Limits reset on
restart and would need shared storage if we ran several instances. The backend trusts the visitor
address forwarded by our proxy only when the request carries a shared secret.

**15a. The forwarder passes the visitor's address with a shared secret.** Cloudflare replaces its own address
header when one of its customers calls another, so the forwarder adds ours. Without the secret, the header is
ignored. Requests that go straight to the backend share one limit, which cannot affect visitors of the site.

**15b. Registration reveals whether an email has an account.** Avoiding this needs email verification.
Login does not reveal it, and registration is rate limited.

**Not in the MVP:** email verification, self-service password reset, teams and roles.

## Dashboard

**15c. No router or data-fetching library yet.** There are five pages and one kind of request, so about 80
lines cover routing. The cost is no shared cache between pages. Recharts draws the charts. It is larger
than the rest of the dashboard, so it loads only on pages that need it.

**15d. Criteria are edited through the API, not the dashboard.** A form for them needs its own design. Until
then, use a `manage` key or `examples/local.py`.

**15e. Stripes as well as colour in the daily chart.** Our green and red look nearly the same to people with
red-green colour blindness, and in a stacked bar they touch. Days are in UTC, so everyone sees the same totals.

## Operations

**16. Native Windows development, Docker optional.** The laptop has 8 GB of RAM. We use a Python
virtual environment, local PostgreSQL and Node.js. Compose is built and tested in CI. PostgreSQL runs from
its ZIP, not the installer: no administrator rights, no permanent service, and localhost only from the
first start. The cost is starting it by hand with `scripts/db.ps1`.

**17. Free hosting is a target, not a guarantee.** The backend is a standard container and the
database is standard PostgreSQL, so either can move. The same demo always runs locally without
hosted services or an AI key.

**18. `/health` never touches the database.** Hosting checks would otherwise keep Neon awake and use
up its free compute hours.

**18a. Test each pooled connection before use.** This adds a tiny query per request, but a database
restart or sleep is then invisible to users. While the database is down, clients get a 503 with no
internal details.

**18b. Migrations run when the backend container starts.** This suits a single instance. Several
instances starting together would need a separate migration step.

**18c. Only JSON replies count as success.** A host that is waking up can answer with its own web page and
status 200. Without this check, the SDK would believe that lost events were delivered.

**18d. Refuse to start with unsafe production settings.** Missing TLS to the database, a missing proxy secret
or an origin without https stops the backend, instead of running with less protection than expected.

**18e. Pages, although Cloudflare now suggests Workers for new projects.** Pages is still supported and needs no
extra tool. The forwarder is one standard function, so moving later is small.

## End-to-end tests

**22. A few browser tests over the whole system, instead of many.** They use the built dashboard, the real
forwarder and security headers, the real backend and PostgreSQL. A small local server stands in for Cloudflare.
Details are covered by the faster tests. Playwright is a development-only dependency and uses the installed Chrome.

## Benchmark

**19. An independent checker decides whether a task was really completed.** It inspects the resulting
files directly and never sees the Agent Run Observatory verdict. This lets us measure Agent Run Observatory itself: failures
caught, failures missed and false alarms.

**19a. Benchmarks are published as files and also stored in the database.** The files are for readers of the
repository, and a test fails if a new run gives other verdicts or tool counts. The database feeds the dashboard.
Its totals are counted in SQL, separately from the script's own count, and a test compares the two.

**19b. Only the owner or a `manage` key can store check results.** An agent's `ingest` key cannot, so an agent
cannot mark its own work as completed.

**20. Published numbers come only from generated result files** that record the code version, date and
environment. CI checks that verdicts and tool counts repeat. Timings vary, so they are reported as a
median and never asserted.

**21. State what the benchmark does not show.** The agents are scripted and the flawed one is designed
to fail. The results show whether Agent Run Observatory detects known problems, not how real LLM agents perform.

## Known limits

Evidence comes from traces sent by the instrumented program. Agent Run Observatory catches agents that are wrong
or overconfident. It cannot catch a developer who deliberately sends fabricated traces.

A verdict is only as good as its criteria. For example, "all tests pass" does not notice an agent that
weakened the tests. The benchmark contains such a case (`convert-dates`), and its results show it being missed.

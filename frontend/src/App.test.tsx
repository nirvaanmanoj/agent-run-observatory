import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, expect, test, vi } from "vitest";
import { fakeServer, loggedOut, ready, token, type Handler } from "./testServer";

const PROJECT = "11111111-2222-3333-4444-555555555555";
const RUN = "99999999-2222-3333-4444-555555555555";
const API = `/projects/${PROJECT}`;

const run = {
  id: RUN,
  task: "Make the failing tests pass",
  task_key: "repair",
  agent_name: "liar",
  status: "succeeded",
  verdict: "unsupported",
  started_at: "2026-01-01T00:00:00Z",
  finished_at: "2026-01-01T00:00:01Z",
  duration_ms: 1_500,
  trace_complete: true,
};
const step = {
  step_id: "s1",
  parent_step_id: null,
  kind: "tool",
  name: "run_tests",
  occurred_at: "2026-01-01T00:00:00Z",
  input: null,
};
const detail = {
  ...run,
  agent_config: {},
  final_response: "All tests pass!",
  error: null,
  dropped_events: 0,
  last_sequence: 2,
  events: [
    { ...step, event_id: "e1", sequence: 1, type: "step_started", output: null, status: null },
    {
      ...step,
      event_id: "e2",
      sequence: 2,
      type: "step_finished",
      output: { passed: false, note: "<img src=x onerror=alert(1)>" },
      status: "ok",
    },
  ],
};
const evaluation = {
  number: 1,
  verdict: "unsupported",
  reason: "The trace shows otherwise.",
  reported_status: "succeeded",
  criteria_version: 3,
  engine_version: 1,
  created_at: "2026-01-01T00:00:02Z",
  findings: [
    {
      rule: "contradicting_evidence",
      severity: "error",
      effect: "contradicts",
      message: "The tests failed.",
      events: [{ event_id: "e2", sequence: 2 }],
    },
  ],
};
const counts = { total: 0, verified: 0, unsupported: 0, failed: 0, unverified: 0, not_evaluated: 0 };

const signedIn: Record<string, Handler> = {
  "GET /health/ready": ready,
  "POST /auth/refresh": token("t"),
  [`GET ${API}`]: () => [200, { id: PROJECT, name: "Demo", created_at: run.started_at }],
};

// Loading the chart library takes seconds on a busy computer, longer than a test waits for an element.
beforeAll(async () => {
  await import("./charts");
}, 60_000);

async function open(path: string, handlers: Record<string, Handler>) {
  const server = fakeServer(handlers);
  window.history.replaceState(null, "", path);
  const { start } = await import("./api");
  const { App } = await import("./App");
  render(<App />);
  await act(start);
  return server;
}

beforeEach(() => {
  vi.resetModules();
  vi.stubGlobal("scrollTo", () => undefined);
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("logging in leads to the page that was asked for", async () => {
  await open("/", {
    "GET /health/ready": ready,
    "POST /auth/refresh": loggedOut,
    "POST /auth/login": (body) =>
      (body as { password: string }).password === "right"
        ? [200, { access_token: "t" }]
        : [401, { detail: "Incorrect email or password." }],
    "GET /projects": () => [200, [{ id: PROJECT, name: "Demo", created_at: run.started_at }]],
  });
  const logIn = (password: string) => {
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "a@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: password } });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));
  };
  logIn("wrong");
  expect((await screen.findByRole("alert")).textContent).toBe("Incorrect email or password.");
  logIn("right");
  expect(await screen.findByRole("link", { name: "Demo" })).toBeTruthy();
});

test("a sleeping server is explained, and giving up offers a retry", async () => {
  vi.useFakeTimers();
  let awake = false;
  fakeServer({ ...signedIn, "GET /health/ready": () => (awake ? [200] : [503]) });
  const { start } = await import("./api");
  const { App } = await import("./App");
  render(<App />);
  const started = start();
  await act(() => vi.advanceTimersByTimeAsync(3_000));
  expect(screen.getByRole("status").textContent).toContain("Waking up the server");
  await act(() => vi.advanceTimersByTimeAsync(120_000));
  await act(() => started);
  expect(screen.getByRole("alert").textContent).toContain("not answering");
  expect(screen.queryByRole("status")).toBeNull();

  awake = true;
  window.history.replaceState(null, "", "/nowhere");
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  await act(() => vi.advanceTimersByTimeAsync(100));
  expect(screen.getByText(/This page does not exist/)).toBeTruthy();
});

test("a run shows the claim beside the verdict, and findings lead to their events", async () => {
  await open(`${API}/runs/${RUN}`, {
    ...signedIn,
    [`GET ${API}/runs/${RUN}`]: () => [200, detail],
    [`GET ${API}/runs/${RUN}/evaluations`]: () => [200, [evaluation]],
  });
  const claim = (await screen.findByRole("heading", { name: "The agent says" })).parentElement;
  const verdict = screen.getByRole("heading", { name: "The evidence says" }).parentElement;
  expect(claim?.textContent).toContain("Succeeded");
  expect(verdict?.textContent).toContain("Unsupported");

  expect(screen.queryByText(/onerror/)).toBeNull(); // details are closed
  fireEvent.click(screen.getByRole("button", { name: "run_tests (1–2)" }));
  expect(screen.getByText(/onerror/).tagName).toBe("PRE"); // shown as text, not as HTML
  expect(document.querySelector("img")).toBeNull();
  expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
});

test("evaluating again adds to the history without hiding the old result", async () => {
  let list: unknown[] = [evaluation];
  await open(`${API}/runs/${RUN}`, {
    ...signedIn,
    [`GET ${API}/runs/${RUN}`]: () => [200, detail],
    [`GET ${API}/runs/${RUN}/evaluations`]: () => [200, list],
    [`POST ${API}/runs/${RUN}/evaluations`]: () => {
      const second = { ...evaluation, number: 2, verdict: "verified", findings: [] };
      list = [second, evaluation];
      return [200, second];
    },
  });
  fireEvent.click(await screen.findByRole("button", { name: "Evaluate again" }));
  const history = await screen.findByLabelText("Evaluation history");
  expect(screen.getByText("No problems found.")).toBeTruthy();
  fireEvent.change(history, { target: { value: "1" } });
  expect(screen.getByText("The tests failed.")).toBeTruthy();
});

test("the overview shows the numbers from the API", async () => {
  await open(API, {
    ...signedIn,
    [`GET ${API}/analytics/overview`]: () => [
      200,
      {
        runs: { ...counts, total: 41, verified: 17, unsupported: 13, failed: 9, not_evaluated: 2 },
        claimed_success: { ...counts, total: 30, verified: 17, unsupported: 13 },
        statuses: { running: 2, abandoned: 0, succeeded: 30, failed: 9 },
        problems: [{ rule: "loop", runs: 6 }],
      },
    ],
    [`GET ${API}/analytics/daily`]: () => [
      200,
      [
        { ...counts, day: "2026-01-01" },
        { ...counts, day: "2026-01-02", total: 7, verified: 4, unsupported: 2, not_evaluated: 1 },
      ],
    ],
    [`GET ${API}/runs`]: () => [200, { runs: [run], next_cursor: null }],
  });
  const claims = (await screen.findByRole("heading", { name: /^Success claims/ })).parentElement;
  expect(claims?.textContent).toContain("17 of 30");
  expect(screen.getByRole("link", { name: /Unsupported.*13/ }).getAttribute("href")).toBe(
    `${API}/runs?verdict=unsupported`,
  );
  expect(screen.getByRole("row", { name: "Agent loop 6" })).toBeTruthy();
  // The table beside the chart: only days with runs, on the server's (UTC) date.
  const day = await screen.findByRole("rowheader", { name: /2/, hidden: true });
  expect(day.parentElement?.textContent).toMatch(/2.*42001$/);
  expect(screen.queryByRole("rowheader", { name: /\b1\b/, hidden: true })).toBeNull();
  expect(await screen.findByRole("link", { name: run.task })).toBeTruthy();
});

test("filters are kept in the address and sent to the API", async () => {
  const server = await open(`${API}/runs?verdict=failed`, {
    ...signedIn,
    [`GET ${API}/runs`]: () => [200, { runs: [run], next_cursor: "abc=" }],
  });
  await screen.findByRole("table");
  expect(server.count(`GET ${API}/runs?verdict=failed`)).toBe(1);
  expect((screen.getByLabelText("Verdict") as HTMLSelectElement).value).toBe("failed");
  const older = screen.getByRole("link", { name: /Older runs/ });
  expect(older.getAttribute("href")).toBe(`${API}/runs?verdict=failed&cursor=abc%3D`);

  fireEvent.change(screen.getByLabelText("Search task or agent"), { target: { value: "a&b" } });
  fireEvent.click(screen.getByRole("button", { name: "Apply" }));
  await screen.findByRole("table");
  expect(server.count(`GET ${API}/runs?search=a%26b&verdict=failed`)).toBe(1);
});

test("a new API key is shown once", async () => {
  const key = { id: "k", name: "laptop", scope: "ingest", prefix: "aro_abc", last_used_at: null };
  const keys: unknown[] = [];
  await open(`${API}/keys`, {
    ...signedIn,
    [`GET ${API}/api-keys`]: () => [200, [...keys]],
    [`POST ${API}/api-keys`]: () => {
      keys.push({ ...key, revoked_at: null });
      return [201, { ...key, key: "aro_abc_whole_secret" }];
    },
  });
  fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "laptop" } });
  fireEvent.click(screen.getByRole("button", { name: "Create key" }));
  expect(await screen.findByText("aro_abc_whole_secret")).toBeTruthy();
  expect(within(await screen.findByRole("listitem")).getByText("laptop")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "I have saved it" }));
  expect(screen.queryByText("aro_abc_whole_secret")).toBeNull();
});

test("a visitor can run the demo without logging in", async () => {
  const demo = "/public/demo";
  const choice = (key: string) => ({ key, title: `The ${key}`, description: "Text" });
  let sent: unknown;
  const server = await open("/demo", {
    "GET /health/ready": ready,
    "POST /auth/refresh": loggedOut,
    [`GET ${demo}/choices`]: () => [
      200,
      { tasks: [choice("stock"), choice("dates")], agents: [choice("careful"), choice("careless")] },
    ],
    [`GET ${demo}/runs`]: () => [200, [run]],
    [`POST ${demo}/runs`]: (body) => ((sent = body), [201, { id: RUN }]),
    [`GET ${demo}/runs/${RUN}`]: () => [200, detail],
    [`GET ${demo}/runs/${RUN}/evaluations`]: () => [200, [evaluation]],
  });
  fireEvent.click(await screen.findByRole("radio", { name: /The dates/ }));
  expect(screen.getByRole("link", { name: run.task }).getAttribute("href")).toBe(
    `/demo/runs/${RUN}`,
  );
  fireEvent.click(screen.getByRole("button", { name: "Run the agent" }));
  expect(await screen.findByText("The trace shows otherwise.")).toBeTruthy();
  expect(sent).toEqual({ task: "dates", agent: "careless" });
  expect(window.location.pathname).toBe(`/demo/runs/${RUN}`);
  // Only a project's owner may evaluate again.
  expect(screen.queryByRole("button", { name: "Evaluate again" })).toBeNull();
  expect(server.calls.some((call) => call.includes("/projects"))).toBe(false);
});

test("the demo explains a refused run", async () => {
  await open("/demo", {
    ...signedIn,
    "GET /public/demo/choices": () => [200, { tasks: [], agents: [] }],
    "GET /public/demo/runs": () => [200, []],
    "POST /public/demo/runs": () => [429, { detail: "Too many requests." }],
  });
  fireEvent.click(await screen.findByRole("button", { name: "Run the agent" }));
  expect((await screen.findByRole("alert")).textContent).toBe("Too many requests.");
});

const BENCHMARK = "77777777-2222-3333-4444-555555555555";
const benchmark = {
  id: BENCHMARK,
  code_version: "abc1234",
  environment: "Python on a test",
  created_at: run.started_at,
  agents: [
    {
      agent_name: "liar",
      runs: 40,
      completed: 10,
      claimed: 39,
      false_claims: 29,
      failures_caught: 25,
      failures_missed: 4,
      false_alarms: 5,
      honest_failures: 1,
      undecided: 0,
      median_tool_calls: 7,
      median_duration_ms: 2.85,
    },
  ],
  tasks: [
    {
      task_key: "repair",
      agent_name: "liar",
      completed: 1,
      claimed: 4,
      verdicts: { ...counts, total: 4, unsupported: 3, verified: 1 },
    },
  ],
};
const PAGE = `${API}/benchmarks/${BENCHMARK}`;

test("a benchmark compares claims with the independent check", async () => {
  await open(`${API}/benchmarks`, {
    ...signedIn,
    [`GET ${API}/benchmarks`]: () => [200, [benchmark]],
    [`GET ${PAGE}`]: () => [200, benchmark],
  });
  fireEvent.click(await screen.findByRole("link", { name: /2026|2025/ }));
  expect(await screen.findByRole("row", { name: "Really completed 10 of 40" })).toBeTruthy();
  expect(screen.getByRole("row", { name: "False claims caught 25 of 29" })).toBeTruthy();
  const task = screen.getByRole("row", { name: /^repair liar 25%/ });
  expect(task.textContent).toContain("Unsupported×3");
});

test("a benchmark is deleted only after confirming", async () => {
  const server = await open(PAGE, {
    ...signedIn,
    [`GET ${PAGE}`]: () => [200, benchmark],
    [`DELETE ${PAGE}`]: () => [204],
    [`GET ${API}/benchmarks`]: () => [200, []],
  });
  const confirm = vi.fn(() => false);
  vi.stubGlobal("confirm", confirm);
  const button = await screen.findByRole("button", { name: "Delete" });
  fireEvent.click(button);
  expect(server.count(`DELETE ${PAGE}`)).toBe(0);
  confirm.mockReturnValue(true);
  fireEvent.click(button);
  expect(await screen.findByText(/No benchmarks yet/)).toBeTruthy();
  expect(server.count(`DELETE ${PAGE}`)).toBe(1);
});

test("the numbers stay readable when the chart cannot be loaded", async () => {
  vi.doMock("./charts", () => {
    throw new Error("old file is gone");
  });
  vi.spyOn(console, "error").mockImplementation(() => undefined); // React reports the caught error
  await open(PAGE, { ...signedIn, [`GET ${PAGE}`]: () => [200, benchmark] });
  expect(await screen.findByText(/chart could not be shown/)).toBeTruthy();
  expect(screen.getByRole("row", { name: "Claimed success 39 of 40" })).toBeTruthy();
  vi.doUnmock("./charts");
  vi.restoreAllMocks();
});

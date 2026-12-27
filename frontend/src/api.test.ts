import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { fakeServer, loggedOut, ready, token, type Handler } from "./testServer";

let client: typeof import("./api");

beforeEach(async () => {
  vi.resetModules(); // the session lives in the module, as it lives in one browser tab
  client = await import("./api");
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const needs =
  (valid: string): Handler =>
  (_body, headers) =>
    headers.get("Authorization") === `Bearer ${valid}` ? [200, ["ok"]] : [401];

test("requests that expire together share one refresh", async () => {
  let issued = 0;
  const server = fakeServer({
    "GET /health/ready": ready,
    "POST /auth/refresh": () => [200, { access_token: `t${++issued}` }],
    "GET /a": needs("t2"),
    "GET /b": needs("t2"),
  });
  await client.start();
  const results = await Promise.all([client.api("GET", "/a"), client.api("GET", "/b")]);
  expect(results).toEqual([["ok"], ["ok"]]);
  expect(server.count("POST /auth/refresh")).toBe(2); // one at the start, one shared
});

test("refreshing takes turns with other tabs", async () => {
  const request = vi.fn((_name: string, action: () => Promise<void>) => action());
  vi.stubGlobal("navigator", { locks: { request } });
  fakeServer({ "GET /health/ready": ready, "POST /auth/refresh": token("t") });
  await client.start();
  expect(request).toHaveBeenCalledWith("aro-refresh", expect.any(Function));
});

test("a refresh is never sent again automatically", async () => {
  const server = fakeServer({
    "GET /health/ready": ready,
    "POST /auth/refresh": () => "offline",
  });
  await client.start();
  expect(server.count("POST /auth/refresh")).toBe(1);
});

test("the server is woken up before the refresh token is used", async () => {
  vi.useFakeTimers();
  let attempts = 0;
  const server = fakeServer({
    "GET /health/ready": () => (++attempts < 3 ? (attempts === 1 ? "offline" : [503]) : [200]),
    "POST /auth/refresh": token("t"),
  });
  const started = client.start();
  await vi.advanceTimersByTimeAsync(5_000);
  await started;
  expect(server.calls).toEqual([
    "GET /health/ready",
    "GET /health/ready",
    "GET /health/ready",
    "POST /auth/refresh",
  ]);
});

test("a web page instead of an API reply means the server is still waking up", async () => {
  vi.useFakeTimers();
  let attempts = 0;
  const server = fakeServer({
    "GET /health/ready": () => [200, ++attempts === 1 ? "<html>Loading</html>" : {}],
    "POST /auth/refresh": token("t"),
    "POST /a": () => [200, "<html>Loading</html>"],
  });
  const started = client.start();
  await vi.advanceTimersByTimeAsync(2_000);
  await started;
  expect(server.count("GET /health/ready")).toBe(2);
  await expect(client.api("POST", "/a")).rejects.toThrow("waking up");
});

test("reads are retried, but writes are sent only once", async () => {
  vi.useFakeTimers();
  let reads = 0;
  const server = fakeServer({
    "GET /health/ready": ready,
    "POST /auth/refresh": token("t"),
    "GET /a": () => (++reads === 1 ? [503] : [200, "data"]),
    "POST /a": () => "offline",
  });
  await client.start();
  const reading = client.api("GET", "/a");
  await vi.advanceTimersByTimeAsync(1_000);
  expect(await reading).toBe("data");
  await expect(client.api("POST", "/a")).rejects.toThrow("did not answer");
  expect(server.count("POST /a")).toBe(1);
});

test("a failed logout is reported instead of pretending", async () => {
  fakeServer({
    "GET /health/ready": ready,
    "POST /auth/refresh": token("t"),
    "POST /auth/logout": () => [503, { detail: "Database unavailable." }],
    "GET /a": needs("t"),
  });
  await client.start();
  await expect(client.logOut()).rejects.toThrow("Database unavailable.");
  expect(await client.api("GET", "/a")).toEqual(["ok"]);
});

test("tokens are never written to browser storage", async () => {
  const save = vi.spyOn(Storage.prototype, "setItem");
  fakeServer({
    "GET /health/ready": ready,
    "POST /auth/refresh": loggedOut,
    "POST /auth/login": token("secret-token"),
  });
  await client.start();
  await client.logIn("a@example.com", "password", false);
  expect(save).not.toHaveBeenCalled();
  expect(document.cookie).toBe("");
});

test("validation errors name the field", async () => {
  fakeServer({
    "GET /health/ready": ready,
    "POST /auth/refresh": token("t"),
    "POST /a": () => [422, { detail: [{ loc: ["body", "name"], msg: "Too short" }] }],
  });
  await client.start();
  await expect(client.api("POST", "/a")).rejects.toThrow("name: Too short");
});

import { afterEach, expect, test, vi } from "vitest";
import { onRequest } from "../functions/api/[[path]]";

const env = { BACKEND_URL: "https://backend.example", PROXY_SECRET: "real-secret" };

afterEach(() => vi.unstubAllGlobals());

function backend(answer: () => Response = () => Response.json({})) {
  const fake = vi.fn<(url: URL, init: RequestInit) => Promise<Response>>(async () => answer());
  vi.stubGlobal("fetch", fake);
  return () => {
    const [url, init] = fake.mock.calls[0] ?? [];
    return { url: String(url), headers: new Headers(init?.headers), redirect: init?.redirect };
  };
}

test("adds the visitor address and secret, replacing invented ones", async () => {
  const sent = backend();
  const headers = {
    "CF-Connecting-IP": "203.0.113.1",
    "X-Client-Address": "invented",
    "X-Proxy-Secret": "invented",
    Authorization: "Bearer t",
  };
  await onRequest({ request: new Request("https://site.example/api/v1/a?b=c", { headers }), env });
  expect(sent().url).toBe("https://backend.example/api/v1/a?b=c");
  expect(sent().headers.get("X-Client-Address")).toBe("203.0.113.1");
  expect(sent().headers.get("X-Proxy-Secret")).toBe("real-secret");
  expect(sent().headers.get("Authorization")).toBe("Bearer t");
  expect(sent().redirect).toBe("manual");
});

test("a request cannot choose another server", async () => {
  for (const path of ["//evil.example/api", "/api/..//evil.example", "/api/@evil.example"]) {
    const sent = backend();
    await onRequest({ request: new Request(`https://site.example${path}`), env });
    expect(new URL(sent().url).origin).toBe("https://backend.example");
  }
});

test("without settings or a reachable backend it answers 503", async () => {
  const request = new Request("https://site.example/api/v1/health");
  expect((await onRequest({ request, env: {} })).status).toBe(503);
  backend(() => {
    throw new TypeError("unreachable");
  });
  expect((await onRequest({ request, env })).status).toBe(503);
});

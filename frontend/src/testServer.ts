/** Stands in for the backend in tests. */
import { vi } from "vitest";

type Answer = [status: number, body?: unknown] | "offline";
export type Handler = (body: unknown, headers: Headers) => Answer;

/** Handlers are keyed by "METHOD /path". A path without a query matches any query. */
export function fakeServer(handlers: Record<string, Handler>) {
  const calls: string[] = [];
  const respond = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const key = `${init?.method ?? "GET"} ${String(input).replace("/api/v1", "")}`;
    calls.push(key);
    await Promise.resolve();
    const handler = handlers[key] ?? handlers[key.split("?")[0] ?? ""];
    if (!handler) throw new Error(`Unexpected request: ${key}`);
    const body: unknown = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    const answer = handler(body, new Headers(init?.headers));
    if (answer === "offline") throw new TypeError("Failed to fetch");
    const [status, data] = answer;
    if (status === 204) return new Response(null, { status });
    if (typeof data === "string" && data.startsWith("<")) {
      return new Response(data, { status, headers: { "Content-Type": "text/html" } });
    }
    return Response.json(data ?? {}, { status });
  };
  vi.stubGlobal("fetch", respond);
  return { calls, count: (key: string) => calls.filter((call) => call === key).length };
}

export const ready: Handler = () => [200, { status: "ready" }];
export const token = (value: string): Handler => () => [200, { access_token: value }];
export const loggedOut: Handler = () => [401, { detail: "Please log in again." }];

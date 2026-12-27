/** Requests to the backend, and the login session behind them. See "Login sessions" in docs/ARCHITECTURE.md. */
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";

const BASE = "/api/v1";
const SLOW_AFTER = 2_500; // then tell the user that the server is waking up
const GIVE_UP_AFTER = 120_000;

export class ApiError extends Error {
  constructor(
    readonly status: number, // 0 if the server never answered
    message: string,
  ) {
    super(message);
  }
}

// --- session state, shared by the whole page

export interface Session {
  status: "starting" | "signedOut" | "signedIn";
  waking: boolean;
  startError: string | null;
}

// Only in memory: scripts injected into the page later could read localStorage.
let accessToken: string | null = null;
let session: Session = { status: "starting", waking: false, startError: null };
let slowRequests = 0;
const listeners = new Set<() => void>();

function update(changes: Partial<Session>) {
  session = { ...session, ...changes };
  listeners.forEach((listener) => listener());
}

export function useSession(): Session {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => session,
  );
}

function signOutHere() {
  accessToken = null;
  update({ status: "signedOut" });
}

// --- sending

function sleep(milliseconds: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(resolve, milliseconds);
    signal?.addEventListener("abort", () => {
      clearTimeout(timer);
      reject(signal.reason);
    });
  });
}

/** Reading is safe to repeat, so keep trying while a sleeping server wakes up. */
async function read(path: string, signal?: AbortSignal): Promise<Response> {
  const deadline = Date.now() + GIVE_UP_AFTER;
  let delay = 1_000;
  let slow = false;
  const markSlow = () => {
    if (slow) return;
    slow = true;
    slowRequests += 1;
    update({ waking: true });
  };
  const timer = setTimeout(markSlow, SLOW_AFTER);
  try {
    for (;;) {
      const timeout = AbortSignal.timeout(60_000);
      try {
        const response = await fetch(BASE + path, {
          headers: authorization(),
          signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
        });
        if (![502, 503, 504].includes(response.status) && isFromOurApi(response)) return response;
      } catch (error) {
        if (signal?.aborted) throw error;
      }
      if (Date.now() + delay > deadline) {
        throw new ApiError(0, "The server is not answering. Please try again in a few minutes.");
      }
      markSlow();
      await sleep(delay, signal);
      delay = Math.min(delay * 2, 8_000);
    }
  } finally {
    clearTimeout(timer);
    if (slow) {
      slowRequests -= 1;
      update({ waking: slowRequests > 0 });
    }
  }
}

/** A host that is still waking up may answer with a web page of its own, even with status 200. */
function isFromOurApi(response: Response): boolean {
  const type = response.headers.get("Content-Type") ?? "";
  return !response.ok || response.status === 204 || type.startsWith("application/json");
}

/** Sent once only: if the reply is lost, we cannot know whether the change was made. */
async function write(method: string, path: string, body: unknown): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(BASE + path, {
      method,
      headers: {
        ...authorization(),
        "Content-Type": "application/json",
        "X-Requested-With": "XMLHttpRequest", // the backend's CSRF check
      },
      body: JSON.stringify(body ?? {}),
      signal: AbortSignal.timeout(90_000),
    });
  } catch {
    throw new ApiError(0, "The server did not answer. Check whether the change was made.");
  }
  if (!isFromOurApi(response)) {
    throw new ApiError(0, "The server is still waking up. Please try again in a minute.");
  }
  return response;
}

function authorization(): Record<string, string> {
  return accessToken ? { Authorization: `Bearer ${accessToken}` } : {};
}

async function errorFrom(response: Response): Promise<ApiError> {
  let message = `The server answered with error ${response.status}.`;
  try {
    const { detail } = (await response.json()) as { detail?: unknown };
    if (typeof detail === "string") message = detail;
    if (Array.isArray(detail)) {
      const problems = detail as { loc: (string | number)[]; msg: string }[];
      message = problems.map((p) => `${p.loc.at(-1) ?? "input"}: ${p.msg}`).join(". ");
    }
  } catch {
    // not JSON, so keep the general message
  }
  return new ApiError(response.status, message);
}

// --- login

let refreshing: Promise<void> | null = null;

/**
 * Each refresh token works once, and using one twice ends the session. So requests in this tab
 * share one refresh, and other tabs wait for the lock and then use the new cookie.
 */
function refresh(): Promise<void> {
  const swap = async () => {
    const response = await write("POST", "/auth/refresh", null);
    if (response.status === 401) signOutHere();
    await acceptToken(response);
  };
  refreshing ??= (
    "locks" in navigator ? navigator.locks.request("aro-refresh", swap) : swap()
  ).finally(() => {
    refreshing = null;
  });
  return refreshing;
}

async function acceptToken(response: Response) {
  if (!response.ok) throw await errorFrom(response);
  accessToken = ((await response.json()) as { access_token: string }).access_token;
  update({ status: "signedIn", startError: null });
}

/** Called when the page opens: wake the server, then see whether the browser is still logged in. */
export async function start(): Promise<void> {
  update({ status: "starting", startError: null });
  try {
    await read("/health/ready");
    await refresh();
  } catch (error) {
    if (session.status !== "signedOut") update({ startError: messageOf(error) });
  }
}

export async function logIn(email: string, password: string, isNew: boolean): Promise<void> {
  await acceptToken(
    await write("POST", isNew ? "/auth/register" : "/auth/login", { email, password }),
  );
}

export async function logOut(): Promise<void> {
  const response = await write("POST", "/auth/logout", null);
  if (!response.ok) throw await errorFrom(response); // still logged in, so do not pretend
  signOutHere();
}

// --- the rest of the API

export async function api<T>(
  method: "GET" | "POST" | "PUT" | "DELETE",
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const send = () => (method === "GET" ? read(path, signal) : write(method, path, body));
  const usedToken = accessToken;
  let response = await send();
  if (response.status === 401) {
    // Refused before anything happened, so repeating it with a new token is safe.
    if (accessToken === usedToken) await refresh();
    response = await send();
    if (response.status === 401) signOutHere();
  }
  if (!response.ok) throw await errorFrom(response);
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export function messageOf(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Please try again.";
}

export interface Loaded<T> {
  data: T | null;
  error: string | null;
  reload: () => void;
}

/** Load data for a page. Keeps showing the old data while reloading the same path. */
export function useApi<T>(path: string): Loaded<T> {
  const [result, setResult] = useState<{ path: string; data: T | null; error: string | null }>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    api<T>("GET", path, undefined, controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) setResult({ path, data, error: null });
      },
      (error: unknown) => {
        if (!controller.signal.aborted) setResult({ path, data: null, error: messageOf(error) });
      },
    );
    return () => controller.abort();
  }, [path, attempt]);
  const reload = useCallback(() => setAttempt((n) => n + 1), []);
  const current = result?.path === path ? result : null;
  return { data: current?.data ?? null, error: current?.error ?? null, reload };
}

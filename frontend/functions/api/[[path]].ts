/**
 * Runs on Cloudflare and forwards /api/* to the backend, so that the dashboard and the API share one
 * address. The login cookie then belongs to this site, and no cross-site access is needed.
 */
interface Context {
  request: Request;
  env: { BACKEND_URL?: string; PROXY_SECRET?: string };
}

const unavailable = () =>
  Response.json({ detail: "The server is not available." }, { status: 503 });

export async function onRequest({ request, env }: Context): Promise<Response> {
  // Previews of other branches have no settings, so they cannot reach the real backend.
  if (!env.BACKEND_URL || !env.PROXY_SECRET) return unavailable();

  // Change only the path, so nothing in the request can choose another server.
  const requested = new URL(request.url);
  const target = new URL(env.BACKEND_URL);
  target.pathname = requested.pathname;
  target.search = requested.search;

  const headers = new Headers(request.headers);
  // Replace whatever the visitor sent under these names.
  headers.set("X-Client-Address", request.headers.get("CF-Connecting-IP") ?? "unknown");
  headers.set("X-Proxy-Secret", env.PROXY_SECRET);
  try {
    return await fetch(target, {
      method: request.method,
      headers,
      body: request.body,
      redirect: "manual", // following one could send the secret elsewhere
      duplex: "half",
    } as RequestInit);
  } catch {
    return unavailable();
  }
}

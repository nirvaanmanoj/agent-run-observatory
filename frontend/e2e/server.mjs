/** Stands in for Cloudflare Pages: the built files with their headers, and the real forwarder. */
import { existsSync, readFileSync, statSync } from "node:fs";
import http from "node:http";
import { extname, join } from "node:path";
import { onRequest } from "../functions/api/[[path]].ts";

const DIST = "dist";
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html" };
const headers = Object.fromEntries(
  readFileSync(join(DIST, "_headers"), "utf8")
    .split("\n")
    .filter((line) => line.startsWith("  "))
    .map((line) => line.trim().split(/:\s*(.*)/s, 2)),
);

async function forward(request, response) {
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  const sent = new Headers(request.headers);
  for (const name of ["host", "connection", "content-length"]) sent.delete(name);
  sent.set("CF-Connecting-IP", "203.0.113.7");
  const answer = await onRequest({
    request: {
      url: `http://localhost${request.url}`,
      method: request.method,
      headers: sent,
      body: chunks.length ? Buffer.concat(chunks) : undefined,
    },
    env: process.env,
  });
  const received = new Headers(answer.headers);
  for (const name of ["content-encoding", "transfer-encoding", "connection"]) received.delete(name);
  response.writeHead(answer.status, [...received].flat());
  response.end(Buffer.from(await answer.arrayBuffer()));
}

http
  .createServer((request, response) => {
    const path = new URL(request.url, "http://localhost").pathname;
    if (path.startsWith("/api/")) return forward(request, response);
    const file = join(DIST, path);
    const found = existsSync(file) && statSync(file).isFile() ? file : join(DIST, "index.html");
    response.writeHead(200, { ...headers, "Content-Type": TYPES[extname(found)] ?? "text/plain" });
    return response.end(readFileSync(found));
  })
  .listen(Number(process.env.PORT), "localhost");

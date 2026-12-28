/** End-to-end tests: a real browser, the built dashboard, the real forwarder and backend. */
import { existsSync, readFileSync } from "node:fs";
import { defineConfig } from "@playwright/test";

const setting = (name) =>
  process.env[name] ??
  (existsSync("../.env") ? readFileSync("../.env", "utf8") : "").match(
    new RegExp(`^${name}=(.*)$`, "m"),
  )?.[1];

const database = setting("TEST_DATABASE_URL")?.trim();
if (!database?.split("?")[0].endsWith("_test")) {
  throw new Error("TEST_DATABASE_URL must name a database that ends in _test");
}
const local = process.platform === "win32" ? "..\\.venv\\Scripts\\python" : "../.venv/bin/python";
const python = process.env.CI ? "python" : local;
const page = "http://localhost:4173";
const secret = "only-for-tests-only-for-tests-only-for-tests";

export default defineConfig({
  testDir: "e2e",
  testMatch: "*.e2e.ts",
  forbidOnly: !!process.env.CI,
  retries: 0, // a test that passes only sometimes should be noticed
  reporter: "list",
  use: { baseURL: page, channel: "chrome", trace: "retain-on-failure" },
  // Other ports than in development, so both can run at once.
  webServer: [
    {
      command: `${python} -m app.migrate && ${python} -m uvicorn app.main:create_app --factory --port 8010 --log-level warning --app-dir ../backend`,
      env: {
        PYTHONPATH: "../backend",
        DATABASE_URL: database,
        SECRET_KEY: secret,
        PROXY_SECRET: secret,
        ALLOWED_ORIGINS: JSON.stringify([page]),
        ENVIRONMENT: "development",
        REGISTRATION_OPEN: "true",
      },
      url: "http://127.0.0.1:8010/api/v1/health/ready",
    },
    {
      command: "node e2e/server.mjs",
      env: { BACKEND_URL: "http://127.0.0.1:8010", PROXY_SECRET: secret, PORT: "4173" },
      url: page,
    },
  ],
});

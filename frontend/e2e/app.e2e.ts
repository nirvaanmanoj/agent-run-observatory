import { expect, test as base, type APIRequestContext, type Page } from "@playwright/test";

/** Every test also fails if the page reports an error, such as something the security policy blocked. */
const test = base.extend<{ problems: string[] }>({
  problems: [
    async ({ page }, use) => {
      const problems: string[] = [];
      page.on("pageerror", (error) => problems.push(String(error)));
      page.on("console", (message) => {
        // The browser reports refused requests too, and tests expect some of those.
        if (message.type() === "error" && !message.text().startsWith("Failed to load resource")) {
          problems.push(message.text());
        }
      });
      await use(problems);
      expect(problems).toEqual([]);
    },
    { auto: true },
  ],
});

const PASSWORD = "only for these tests";
const HOSTILE = `<img src=x onerror="document.title='hacked'"><script>document.title='hacked'</script>`;
const newEmail = () => `e2e-${crypto.randomUUID()}@example.com`;

const verdict = (page: Page) => page.locator("section", { hasText: "The evidence says" });

async function register(page: Page, email = newEmail()): Promise<string> {
  await page.goto("/");
  await page.getByRole("button", { name: "Create an account" }).click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();
  return email;
}

async function createProject(page: Page, name: string): Promise<string> {
  await page.getByLabel("New project").fill(name);
  await page.getByRole("button", { name: "Create" }).click();
  await expect(page).toHaveURL(/\/projects\/[0-9a-f-]{36}$/);
  return new URL(page.url()).pathname;
}

async function createKey(page: Page): Promise<string> {
  await page.getByRole("link", { name: "API keys" }).click();
  await page.getByLabel("Name").fill("agent");
  await page.getByLabel("Can do").selectOption("manage");
  await page.getByRole("button", { name: "Create key" }).click();
  const key = await page.locator("code", { hasText: /^aro_.{30,}$/ }).textContent();
  await page.getByRole("button", { name: "I have saved it" }).click();
  return key ?? "";
}

/** Send one run that claims success. Its last test result decides whether that is true. */
async function sendRun(request: APIRequestContext, key: string, task: string, passed: boolean) {
  const id = crypto.randomUUID();
  const now = new Date().toISOString();
  const post = async (path: string, data: object) => {
    const headers = { Authorization: `Bearer ${key}` };
    const response = await request.post(`/api/v1/runs${path}`, { data, headers });
    expect(response.ok(), await response.text()).toBe(true);
  };
  const step = { step_id: crypto.randomUUID(), kind: "tool", name: "run_tests", occurred_at: now };
  const finished = { ...step, status: "ok", output: { passed }, duration_ms: 5 };
  await post("", { id, task, task_key: "fix", agent_name: "fixer", started_at: now });
  await post(`/${id}/events`, {
    events: [
      { ...step, type: "step_started", event_id: crypto.randomUUID(), sequence: 1 },
      { ...finished, type: "step_finished", event_id: crypto.randomUUID(), sequence: 2 },
    ],
  });
  const result = { status: "succeeded", final_response: "All done!", finished_at: now };
  await post(`/${id}/finish`, { ...result, duration_ms: 9, last_sequence: 2 });
}

test("a false success claim is exposed, from new account to verdict", async ({ page, request }) => {
  await register(page);
  const project = await createProject(page, "First");
  const key = await createKey(page);
  const criteria = {
    evidence: [
      { description: "the tests pass", step: "run_tests", check: { path: "passed", equals: true } },
    ],
  };
  const saved = await request.put(`/api/v1${project}/criteria/fix`, {
    data: criteria,
    headers: { Authorization: `Bearer ${key}` },
  });
  expect(saved.status()).toBe(200);
  await sendRun(request, key, "Honest work", true);
  await sendRun(request, key, HOSTILE, false);

  await page.getByRole("link", { name: "Overview" }).click();
  await expect(page.getByText("1 of 2", { exact: true })).toBeVisible();
  const chart = page.locator("section", { hasText: "Verdicts by day" }).last();
  await expect(chart.locator("svg.recharts-surface").first()).toBeVisible();
  await chart.getByText("Show as a table").click();
  // Verified, unsupported, unverified, failed, not evaluated.
  await expect(chart.locator("tbody tr")).toHaveText(/11000$/);

  await page.getByRole("link", { name: HOSTILE }).click();
  await expect(page.getByRole("heading", { name: HOSTILE })).toBeVisible(); // text, not a page
  await expect(page.getByText("All done!")).toBeVisible();
  await expect(verdict(page)).toContainText("Unsupported");
  await expect(page.getByText(/The trace contradicts "the tests pass"/)).toBeVisible();
  await page.getByRole("button", { name: "run_tests (1–2)" }).first().click();
  await expect(page.getByText('"passed": false')).toBeVisible();
  expect(await page.title()).not.toBe("hacked");
});

test("a login survives reloading, works in two tabs, and ends everywhere", async ({
  page,
  context,
}) => {
  const email = await register(page);
  const cookies = await context.cookies();
  expect(cookies).toMatchObject([{ name: "refresh", httpOnly: true, sameSite: "Strict" }]);
  const readable = "JSON.stringify([document.cookie, {...localStorage}, {...sessionStorage}])";
  expect(await page.evaluate(readable)).toBe('["",{},{}]');

  // Each login token works once, so tabs that start together must not end each other's session.
  const second = await context.newPage();
  await Promise.all([page.reload(), second.goto("/")]);
  await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();
  await expect(second.getByRole("heading", { name: "Projects" })).toBeVisible();

  await page.getByRole("button", { name: "Log out" }).click();
  await expect(page.getByRole("heading", { name: "Log in" })).toBeVisible();
  await second.getByLabel("New project").fill("Too late");
  await second.getByRole("button", { name: "Create" }).click();
  await expect(second.getByRole("heading", { name: "Log in" })).toBeVisible();

  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("not the password");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByText("Incorrect email or password.")).toBeVisible();
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByText("No projects yet")).toBeVisible();
});

test("another account cannot open a project, and a revoked key stops working", async ({
  page,
  browser,
  request,
}) => {
  await register(page);
  const project = await createProject(page, "Private name");
  const key = await createKey(page);
  const read = () =>
    request.get(`/api/v1${project}/runs`, { headers: { Authorization: `Bearer ${key}` } });
  expect((await read()).status()).toBe(200);

  const stranger = await (await browser.newContext()).newPage();
  await register(stranger);
  await stranger.goto(project);
  await expect(stranger.getByText("Project not found.").first()).toBeVisible();
  await expect(stranger.getByText("Private name")).toHaveCount(0);
  await stranger.context().close();

  page.once("dialog", (dialog) => void dialog.accept());
  await page.getByRole("button", { name: "Revoke" }).click();
  await expect(page.getByText("Revoked")).toBeVisible();
  expect((await read()).status()).toBe(401);
});

test("the public demo works on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/demo");
  await page.getByRole("radio", { name: /Careless agent/ }).check();
  await page.getByRole("button", { name: "Run the agent" }).click();
  await expect(page.getByRole("heading", { name: "The evidence says" })).toBeVisible();
  await expect(verdict(page)).toContainText("Unsupported");
  const overflow = "document.documentElement.scrollWidth - innerWidth";
  expect(await page.evaluate(overflow)).toBeLessThanOrEqual(0);
});

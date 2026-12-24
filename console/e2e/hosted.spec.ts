import { expect, test, type Page } from "@playwright/test";
import {
  ACCESS_SERVER, AGENT, CHANGED_FILE, HOSTED_READ_TOKEN, HOSTED_SERVER, HOSTED_TOKEN, HOSTED_USER, HOSTED_WORKDIR, ISSUER, NEW_LINE, OLD_LINE,
  SERVER, hostedAip,
} from "./aip";

// The hosted, read-only console (aip#35): the built page as static files with a `console.json` naming its server,
// which `aip-console --static` writes, behind a plain web server (e2e/static.mjs) under a path of its own. No
// launcher, no `aip` beside it. Its server has tokens and asks every caller for one, as a server off this machine
// does: zach's, which may do everything, and a read-only one with no name.
//
// Every test starts in a browser that keeps nothing, so each begins signed out.

let runId = "";

test.beforeAll(() => {
  // A run for the history, the record and the traffic: zach's agent classifies and drafts a reply.
  const said = (out: string) => JSON.parse(out) as { run_id: string; done?: boolean };
  let stop = said(hostedAip(["run", AGENT, "--inputs", "-", "--workdir", HOSTED_WORKDIR], { message: "When is my invoice due?" }));
  stop = said(hostedAip(["resume", stop.run_id, "--answers", "-"], { billing: true, tone: "calm" }));
  stop = said(hostedAip(["resume", stop.run_id, "--answers", "-"], { reply: "On the 1st." }));
  expect(stop.done).toBe(true);
  runId = stop.run_id;
});

const screen = (page: Page) => page.getByTestId("sign-in");
const rows = (page: Page) => page.getByTestId("catalog-row");

/** Sign in on the screen the page opened on. */
async function signIn(page: Page, token: string): Promise<void> {
  await expect(screen(page)).toBeVisible({ timeout: 30_000 });
  await screen(page).getByLabel("token").fill(token);
  await page.getByTestId("sign-in-submit").click();
}

/** The requests a page made to a launcher's endpoints (`/console/...` at the root of its host): a hosted page makes none. */
function launcherCalls(page: Page): string[] {
  const calls: string[] = [];
  page.on("request", (request) => { if (new URL(request.url()).pathname.startsWith("/console/")) calls.push(request.url()); });
  return calls;
}

test("with no token the console opens on the sign-in screen, not on a catalog with an error", async ({ page }) => {
  const calls = launcherCalls(page);
  await page.goto("./");
  await expect(screen(page)).toBeVisible({ timeout: 30_000 });
  await expect(screen(page).getByRole("heading", { level: 1 })).toHaveText("Sign in");
  await expect(page.getByTestId("sign-in-server")).toHaveText(HOSTED_SERVER);
  // Nothing to mistake for the token's box: no search, no list, no error; and nobody is signed in.
  await expect(page.getByRole("searchbox")).toHaveCount(0);
  await expect(page.locator("main input")).toHaveCount(1);
  await expect(rows(page)).toHaveCount(0);
  await expect(page.getByRole("alert")).toHaveCount(0);
  await expect(page.getByTestId("signed-in")).toHaveCount(0);
  await expect(page.getByTestId("console-target")).toHaveText(HOSTED_SERVER);
  // Every address opens on it, the server's page too.
  for (const hash of ["#/runs", "#/audit", "#/server", `#/p/${AGENT}`]) {
    await page.goto(`./${hash}`);
    await expect(screen(page)).toBeVisible();
  }
  expect(calls).toEqual([]);
});

test("a token the server refuses says why; one it accepts opens the catalog, and the header says whose it is and what it allows", async ({ page }) => {
  await page.goto("./");
  await signIn(page, "not-a-token");
  await expect(page.getByTestId("sign-in-problem")).toHaveText("the bearer token is not recognised");
  await expect(screen(page)).toBeVisible();
  await expect(rows(page)).toHaveCount(0);
  expect(await page.evaluate(() => localStorage.getItem("aip.token"))).toBeNull();

  // Nothing typed is a token either.
  await signIn(page, "   ");
  await expect(page.getByTestId("sign-in-problem")).toHaveText("give a token");

  await signIn(page, HOSTED_TOKEN);
  await expect(rows(page).first()).toBeVisible({ timeout: 30_000 });
  await expect(screen(page)).toHaveCount(0);
  await expect(page.getByTestId("signed-in-user")).toHaveText(HOSTED_USER);
  await expect(page.getByTestId("signed-in-allows")).toHaveText("may read, record runs and publish");
});

test("the read-only token: no name, and the header says it only reads", async ({ page }) => {
  // The address asked for is where signing in lands.
  await page.goto("./#/runs");
  await signIn(page, HOSTED_READ_TOKEN);
  await expect(page.locator(`[data-testid="run-row"][data-run-id="${runId}"]`)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("signed-in-user")).toHaveText("signed in");
  await expect(page.getByTestId("signed-in-allows")).toHaveText("read only");
  await page.goto("./#/server");
  await expect(page.getByTestId("server-signed-in")).toContainText("a token with no name");
  await expect(page.getByTestId("server-allows")).toHaveText("read only");
});

test("the browser remembers the token: a new tab is signed in, and signing out clears it in both", async ({ page, context }) => {
  await page.goto("./");
  await signIn(page, HOSTED_TOKEN);
  await expect(rows(page).first()).toBeVisible({ timeout: 30_000 });

  // A new tab, and the same tab loaded again: neither asks.
  const tab = await context.newPage();
  await tab.goto("./#/runs");
  await expect(tab.getByTestId("run-row").first()).toBeVisible({ timeout: 30_000 });
  await expect(screen(tab)).toHaveCount(0);
  await expect(tab.getByTestId("signed-in-user")).toHaveText(HOSTED_USER);
  await page.reload();
  await expect(rows(page).first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("signed-in-user")).toHaveText(HOSTED_USER);

  // Sign out: the token is gone from the browser, this tab is on the sign-in screen, and the other one follows.
  await page.getByTestId("sign-out").click();
  await expect(screen(page)).toBeVisible();
  await expect(page.getByTestId("sign-in-problem")).toHaveCount(0);
  await expect(page.getByTestId("signed-in")).toHaveCount(0);
  expect(await page.evaluate(() => localStorage.getItem("aip.token"))).toBeNull();
  await expect(screen(tab)).toBeVisible();
  await tab.reload();
  await expect(screen(tab)).toBeVisible({ timeout: 30_000 });
  await expect(tab.getByTestId("run-row")).toHaveCount(0);
});

test("a token the server stops accepting signs the page out, and the screen says why", async ({ page }) => {
  await page.goto("./");
  await signIn(page, HOSTED_TOKEN);
  await expect(rows(page).first()).toBeVisible({ timeout: 30_000 });
  // The server's operator took the token out of its config: the next call is refused.
  await page.route(`${HOSTED_SERVER}/runs*`, (route) => route.fulfill({
    status: 401, contentType: "application/json", headers: { "access-control-allow-origin": "*" },
    body: JSON.stringify({ error: { kind: "invalid_token", message: "the bearer token is not recognised" } }),
  }));
  await page.getByRole("link", { name: "history", exact: true }).click();
  await expect(screen(page)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("sign-in-problem")).toHaveText("the bearer token is not recognised");
  expect(await page.evaluate(() => localStorage.getItem("aip.token"))).toBeNull();
});

test("Run and the Studio are not offered: the page says they need aip-console on your own machine", async ({ page }) => {
  const calls = launcherCalls(page);
  await page.goto("./");
  await signIn(page, HOSTED_TOKEN);
  await expect(rows(page).first()).toBeVisible({ timeout: 30_000 });
  const nav = page.locator("nav.top-nav");
  await expect(nav.getByRole("link")).toHaveText(["catalog", "history", "audit"]);
  await expect(page.getByTestId("read-only")).toHaveText("read-only");
  await expect(page.getByTestId("hosted-note")).toContainText("Run and the Studio need aip-console on your own machine");
  await expect(page.getByTestId("hosted-note")).toContainText(`npx aip-console --server ${HOSTED_SERVER}`);

  // A procedure's page links to neither, and its revisions are read, not pinned or retired.
  await page.goto(`./#/p/${AGENT}`);
  await expect(page.getByTestId("revision-row")).toHaveCount(2, { timeout: 30_000 });
  await expect(page.getByTestId("open-studio")).toHaveCount(0);
  await expect(page.locator("p.links").getByRole("link", { name: "run", exact: true })).toHaveCount(0);
  await expect(page.locator("p.links").getByRole("link", { name: "history", exact: true })).toBeVisible();
  await expect(page.getByTestId("pin")).toHaveCount(0);
  await expect(page.getByTestId("retire")).toHaveCount(0);
  // Nor does a run's.
  await page.goto(`./#/runs/${runId}`);
  await expect(page.getByTestId("run-status")).toHaveText("done", { timeout: 30_000 });
  await expect(page.getByRole("link", { name: "new run" })).toHaveCount(0);

  // Their addresses, from a link kept or shared, say so in place of a page that could not work.
  for (const hash of ["#/run", `#/run/${AGENT}`, "#/studio", `#/studio/${AGENT}`]) {
    await page.goto(`./${hash}`);
    await expect(page.getByTestId("needs-launcher")).toContainText("Run and the Studio need aip-console on your own machine");
    await expect(page.getByTestId("pause-start")).toHaveCount(0);
  }
  expect(calls).toEqual([]);
});

test("each read page opens: catalog, procedure and graph, source, diff, history, a run, run traffic, audit, the server", async ({ page }) => {
  const calls = launcherCalls(page);
  const failures: string[] = [];
  page.on("pageerror", (error) => failures.push(error.message));
  await page.goto("./");
  await signIn(page, HOSTED_READ_TOKEN);

  // The catalog, and its search.
  await expect(page.locator(`[data-testid="catalog-row"][data-name="${AGENT}"]`)).toBeVisible({ timeout: 30_000 });

  // A procedure and its graph.
  await page.goto(`./#/p/${AGENT}`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText(AGENT, { timeout: 30_000 });
  await expect(page.getByTestId("steps")).toHaveAttribute("data-view", "control");
  await expect(page.getByTestId("steps").locator("svg").first()).toBeVisible();
  await expect(page.getByTestId("resolves")).toHaveText("2");

  // Its data flow, and the traffic of its runs.
  await page.goto(`./#/p/${AGENT}?view=data`);
  await expect(page.getByTestId("data-flow-row").first()).toBeVisible({ timeout: 30_000 });
  await page.goto(`./#/p/${AGENT}?view=traffic`);
  const traffic = page.getByTestId("traffic-summary");
  await expect(traffic).toBeVisible({ timeout: 30_000 });
  expect(Number(await traffic.getAttribute("data-runs"))).toBeGreaterThanOrEqual(1);
  await expect(page.getByRole("table", { name: "run traffic" }).locator('[data-testid="traffic-row"][data-step="triage"]')).toBeVisible();

  // Source: procedure.aip and a file beside it.
  await page.goto(`./#/p/${AGENT}@1/files`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText(`${AGENT} source @1`, { timeout: 30_000 });
  await expect(page.getByTestId("file-text")).toHaveAttribute("data-language", "aip");
  await page.goto(`./#/p/${AGENT}@1/files/${CHANGED_FILE}`);
  await expect(page.getByTestId("file-text")).toContainText(OLD_LINE, { timeout: 30_000 });

  // The diff between its two revisions.
  await page.goto(`./#/p/${AGENT}/diff`);
  await expect(page.getByTestId("diff-summary")).toHaveText("0 added, 0 removed, 1 changed, 5 unchanged", { timeout: 30_000 });
  const diff = page.locator(`[data-testid="file-diff"][data-path="${CHANGED_FILE}"]`);
  await expect(diff.getByTestId("line-remove")).toContainText(OLD_LINE);
  await expect(diff.getByTestId("line-add")).toContainText(NEW_LINE);

  // History, and one run's record: recorded with zach's token, so the server says the run is zach's.
  await page.goto("./#/runs");
  const row = page.locator(`[data-testid="run-row"][data-run-id="${runId}"]`);
  await expect(row).toHaveAttribute("data-status", "done", { timeout: 30_000 });
  await page.goto(`./#/runs/${runId}`);
  await expect(page.getByTestId("run-status")).toHaveText("done", { timeout: 30_000 });
  await expect(page.getByTestId("run-user")).toHaveText(HOSTED_USER);
  await expect(page.locator('[data-testid="record-entry"][data-step="triage"]')).toBeVisible();
  await expect(page.getByTestId("run-path")).toBeVisible();

  // Audit: the queries answer.
  await page.goto("./#/audit");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Audit", { timeout: 30_000 });
  await expect(page.locator('[data-testid="audit-query"][data-query="agent-routes"]')).toHaveAttribute("data-state", "rows", { timeout: 30_000 });
  await expect(page.locator(`[data-testid="audit-query"][data-query="agent-routes"] [data-testid="audit-row"][data-name="${AGENT}"]`)).toContainText("by_tone");

  // The server's page: which server, that nothing runs from here, and the token in words; no token box.
  await page.goto("./#/server");
  await expect(page.getByTestId("server-url")).toHaveText(HOSTED_SERVER);
  await expect(page.getByTestId("server-read-only")).toContainText("Run and the Studio need aip-console on your own machine");
  await expect(page.getByTestId("server-allows")).toHaveText("read only");
  await expect(page.getByLabel("bearer token")).toHaveCount(0);

  await expect(page.getByRole("alert")).toHaveCount(0);
  expect(failures).toEqual([]);
  expect(calls).toEqual([]);
});

test("an open server has nothing to sign in to: the console opens on the catalog", async ({ page }) => {
  // The same static page with a console.json that names the open server of the other specs.
  await page.route("**/console.json", (route) => route.fulfill({ contentType: "application/json", body: JSON.stringify({ server: `${SERVER}/` }) }));
  await page.goto("./");
  await expect(rows(page).first()).toBeVisible({ timeout: 30_000 });
  await expect(screen(page)).toHaveCount(0);
  await expect(page.getByTestId("console-target")).toHaveText(SERVER);
  await expect(page.getByTestId("signed-in")).toHaveCount(0);
  await expect(page.getByTestId("sign-out")).toHaveCount(0);
  await expect(page.getByTestId("read-only")).toBeVisible();
  await page.goto("./#/server");
  await expect(page.getByTestId("server-signed-in")).toContainText("this server is open");
});

test("a server with an identity provider: the sign-in screen says to sign in with the aip command, on your own machine", async ({ page }) => {
  await page.route("**/console.json", (route) => route.fulfill({ contentType: "application/json", body: JSON.stringify({ server: ACCESS_SERVER }) }));
  await page.goto("./");
  await expect(screen(page)).toBeVisible({ timeout: 30_000 });
  const provider = page.getByTestId("sign-in-provider");
  await expect(provider).toContainText(`${ACCESS_SERVER} uses an identity provider (${ISSUER})`);
  await expect(page.getByTestId("sign-in-how")).toHaveText(
    `To sign in, start the console on your own machine, where aip login signs you in: npx aip-console --server ${ACCESS_SERVER}.`);
  // No token is asked for: such a server takes none.
  await expect(screen(page).getByLabel("token")).toHaveCount(0);
  await expect(rows(page)).toHaveCount(0);
});

test("a console.json that names no server says so, in place of a page", async ({ page }) => {
  await page.route("**/console.json", (route) => route.fulfill({ contentType: "application/json", body: JSON.stringify({ address: SERVER }) }));
  await page.goto("./");
  await expect(page.getByRole("alert")).toContainText('console.json must name the AIP server: {"server": "https://..."}', { timeout: 30_000 });
});

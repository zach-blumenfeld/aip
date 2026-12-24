import { expect, test, type Page } from "@playwright/test";
import {
  ACCESS_SERVER, ACCESS_STORE, AGENT, BUILTINS, CHANGED_FILE, HOSTED_PAGE, HOSTED_READ_TOKEN, HOSTED_SERVER, HOSTED_STORE, HOSTED_TOKEN, HOSTED_USER, HOSTED_WORKDIR, HR, ISSUER,
  LENDING, NEW_LINE, OLD_LINE, READER, READER_ROLES, REVISED, REVISED_FILE, REVISED_NEW_LINE, REVISED_OLD_LINE, RUNNER, SERVER, SHORT,
  SHORT_LIFETIME, hostedAip, runnerAip,
} from "./aip";

// The hosted, read-only console (aip#35): the built page as static files with a `console.json` naming its server,
// which `aip-console --static` writes, behind a plain web server (e2e/static.mjs) under a path of its own. No
// launcher, no `aip` beside it. Its server has tokens and asks every caller for one, as a server off this machine
// does: zach's, which may do everything, and a read-only one with no name.
// The last tests point the same page at a server with an identity provider, where it signs in at the provider (aip#55).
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
  await expect(page.getByTestId("server-store")).toContainText(`relate file ${HOSTED_STORE}`);   // the read-only token may read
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

// ------------------------------------------------------------------ a server with an identity provider (aip#55)
//
// The same static page with a console.json that names the server of access.spec.ts, whose callers a stand-in
// identity provider signs in. The page sends the browser to the provider's own sign-in page (the authorization-code
// flow with PKCE), which sends it back with a code; the pass that stands for is kept for the tab, renewed, and
// forgotten at sign-out. `ana` reads the lending team's procedures and every run of them; the runs are zach's.

test.describe("a server with an identity provider", () => {
  let lendingRun = "";

  test.beforeAll(() => {
    // zach, signed in with the command under a config file of this spec's own, does the lending team's review: the
    // check fails once, so the loop goes round twice.
    expect(runnerAip(["login"])).toContain(`signed in to ${ACCESS_SERVER} as ${RUNNER}`);
    const said = (out: string) => JSON.parse(out) as { run_id: string; done?: boolean };
    let stop = said(runnerAip(["run", LENDING[0], "--inputs", "-"], { request: "A note." }));
    stop = said(runnerAip(["resume", stop.run_id, "--answers", "-"], { work: "Oi. [break:courteous]" }));
    stop = said(runnerAip(["resume", stop.run_id, "--answers", "-"], { work: "Dear customer." }));
    expect(stop.done).toBe(true);
    lendingRun = stop.run_id;
  });

  /** Point the page at the server with the identity provider, in every tab of the test's browser. */
  const facing = (page: Page) => page.context().route("**/console.json", (route) =>
    route.fulfill({ contentType: "application/json", body: JSON.stringify({ server: ACCESS_SERVER }) }));

  /** From the sign-in screen to the provider's page. */
  async function toProvider(page: Page): Promise<void> {
    await expect(page.getByTestId("sign-in-provider")).toBeVisible({ timeout: 30_000 });
    await page.getByTestId("sign-in-start").click();
    await page.waitForURL(`${ISSUER}/authorize?**`);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Sign in");
  }

  /** Sign in on the provider's page as `user`, which sends the browser back to the console. */
  async function signInAs(page: Page, user: string): Promise<void> {
    await toProvider(page);
    await page.locator(`button[name="user"][value="${user}"]`).click();
    await page.waitForURL(`${HOSTED_PAGE}**`);
    await expect(page.getByTestId("signed-in-user")).toHaveText(user, { timeout: 30_000 });
  }

  /** What the tab keeps of the sign-in. */
  const kept = (page: Page) => page.evaluate(() => JSON.parse(sessionStorage.getItem("aip.pass") ?? "null") as { pass: string; renewal: string | null } | null);

  /** The renewals the page asks the provider for, as they are sent. */
  function renewals(page: Page): string[] {
    const sent: string[] = [];
    page.on("request", (request) => {
      if (request.url() === `${ISSUER}/token` && (request.postData() ?? "").includes("grant_type=refresh_token")) sent.push(request.url());
    });
    return sent;
  }

  test("the sign-in screen sends the browser to the provider, and signing in there opens the page that was asked for", async ({ page }) => {
    const calls = launcherCalls(page);
    await facing(page);
    await page.goto("./#/runs");
    await expect(screen(page)).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("sign-in-provider")).toContainText(`${ACCESS_SERVER} uses an identity provider (${ISSUER})`);
    await expect(page.getByTestId("sign-in-how")).toContainText("Signing in takes you to the identity provider and brings you back to this page");
    // No token is asked for: such a server takes none. And nothing is wrong yet.
    await expect(screen(page).getByLabel("token")).toHaveCount(0);
    await expect(page.getByTestId("sign-in-problem")).toHaveCount(0);
    await expect(page.getByTestId("signed-in")).toHaveCount(0);

    // The provider is asked as a public client with a challenge, to come back to the page's own address.
    await toProvider(page);
    const asked = new URL(page.url()).searchParams;
    expect([asked.get("response_type"), asked.get("client_id"), asked.get("redirect_uri"), asked.get("code_challenge_method"), asked.get("scope")])
      .toEqual(["code", "aip", HOSTED_PAGE, "S256", "openid profile email offline_access"]);
    expect(asked.get("code_challenge")).toMatch(/^[A-Za-z0-9_-]{43}$/);
    await page.locator(`button[name="user"][value="${READER}"]`).click();

    // Back on the page that was asked for, history, signed in: the address carries no code, the header says who
    // and with which roles, and the list is what an auditor of lending_* may read, zach's run.
    await expect(page.locator(`[data-testid="run-row"][data-run-id="${lendingRun}"]`)).toBeVisible({ timeout: 30_000 });
    expect(page.url()).toBe(`${HOSTED_PAGE}#/runs`);
    await expect(screen(page)).toHaveCount(0);
    await expect(page.getByTestId("signed-in-user")).toHaveText(READER);
    await expect(page.getByTestId("signed-in-roles")).toHaveText(READER_ROLES.join(", "));
    await expect(page.getByTestId("read-only")).toBeVisible();
    // The tab keeps the pass and the token that renews it, for its session; nothing outlives the tab.
    const pass = await kept(page);
    expect(pass?.pass.split(".")).toHaveLength(3);
    expect(pass?.renewal).toBeTruthy();
    expect(await page.evaluate(() => [localStorage.length, sessionStorage.getItem("aip.signing-in")])).toEqual([0, null]);

    // A reload is still signed in, with nobody asked.
    await page.reload();
    await expect(page.locator(`[data-testid="run-row"][data-run-id="${lendingRun}"]`)).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("signed-in-user")).toHaveText(READER);

    // What the roles do not allow is the server's sentence, as on one's own machine.
    await page.goto(`./#/p/${HR}`);
    await expect(page.getByRole("alert")).toContainText(`forbidden: ${READER} may not see the procedure '${HR}'`, { timeout: 30_000 });
    expect(calls).toEqual([]);
  });

  test("signed in through the provider, each read page opens: catalog, procedure and graph, source, diff, history, a run, run traffic, audit, the server", async ({ page }) => {
    const calls = launcherCalls(page);
    const failures: string[] = [];
    page.on("pageerror", (error) => failures.push(error.message));
    await facing(page);
    await page.goto("./");
    await signInAs(page, READER);

    // The catalog: the lending team's procedures and the built-ins, and not HR's.
    await expect(rows(page).first()).toBeVisible({ timeout: 30_000 });
    expect(await rows(page).evaluateAll((all) => all.map((row) => row.getAttribute("data-name")).sort())).toEqual([...BUILTINS, ...LENDING].sort());

    // A procedure and its graph, its data flow, and the traffic of its runs.
    await page.goto(`./#/p/${LENDING[0]}`);
    await expect(page.getByRole("heading", { level: 1 })).toContainText(LENDING[0], { timeout: 30_000 });
    await expect(page.getByTestId("steps")).toHaveAttribute("data-view", "control");
    await expect(page.getByTestId("steps").locator("svg").first()).toBeVisible();
    await page.goto(`./#/p/${LENDING[0]}?view=data`);
    await expect(page.getByTestId("data-flow-row").first()).toBeVisible({ timeout: 30_000 });
    await page.goto(`./#/p/${LENDING[0]}?view=traffic`);
    const traffic = page.getByTestId("traffic-summary");
    await expect(traffic).toBeVisible({ timeout: 30_000 });
    expect(Number(await traffic.getAttribute("data-runs"))).toBeGreaterThanOrEqual(1);
    await expect(page.getByRole("table", { name: "run traffic" }).locator('[data-testid="traffic-row"][data-step="draft"]')).toBeVisible();

    // Source: procedure.aip and a file beside it; and the diff between the two revisions of one.
    await page.goto(`./#/p/${REVISED}@1/files`);
    await expect(page.getByRole("heading", { level: 1 })).toContainText(`${REVISED} source @1`, { timeout: 30_000 });
    await expect(page.getByTestId("file-text")).toHaveAttribute("data-language", "aip");
    await page.goto(`./#/p/${REVISED}@1/files/${REVISED_FILE}`);
    await expect(page.getByTestId("file-text")).toContainText(REVISED_OLD_LINE, { timeout: 30_000 });
    await page.goto(`./#/p/${REVISED}/diff`);
    await expect(page.getByTestId("diff-summary")).toContainText("1 changed", { timeout: 30_000 });
    const diff = page.locator(`[data-testid="file-diff"][data-path="${REVISED_FILE}"]`);
    await expect(diff.getByTestId("line-remove")).toContainText(REVISED_OLD_LINE);
    await expect(diff.getByTestId("line-add")).toContainText(REVISED_NEW_LINE);

    // History, and one run's record: zach's run, which an auditor of its procedure reads.
    await page.goto("./#/runs");
    await expect(page.locator(`[data-testid="run-row"][data-run-id="${lendingRun}"]`)).toHaveAttribute("data-status", "done", { timeout: 30_000 });
    await page.goto(`./#/runs/${lendingRun}`);
    await expect(page.getByTestId("run-status")).toHaveText("done", { timeout: 30_000 });
    await expect(page.getByTestId("run-user")).toHaveText(RUNNER);
    await expect(page.locator('[data-testid="record-entry"][data-step="draft"]').first()).toBeVisible();
    await expect(page.getByTestId("run-path")).toBeVisible();
    await expect(page.getByRole("link", { name: "new run" })).toHaveCount(0);

    // Audit: the queries answer about the procedures ana may audit.
    await page.goto("./#/audit");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Audit", { timeout: 30_000 });
    const failing = page.locator('[data-testid="audit-query"][data-query="failing-aggregations"]');
    await expect(failing).toHaveAttribute("data-state", "rows", { timeout: 30_000 });
    await expect(failing.locator(`[data-testid="audit-row"][data-name="${LENDING[0]}"]`)).toContainText("all_hold");

    // The server's page: which server, that nothing runs from here, the identity provider, who and with which roles.
    await page.goto("./#/server");
    await expect(page.getByTestId("server-url")).toHaveText(ACCESS_SERVER);
    await expect(page.getByTestId("server-store")).toContainText(`relate file ${ACCESS_STORE}`);
    await expect(page.getByTestId("server-read-only")).toContainText("Run and the Studio need aip-console on your own machine");
    await expect(page.getByTestId("issuer")).toHaveText(ISSUER);
    await expect(page.getByTestId("issuer-note")).toContainText("this page signed you in there");
    await expect(page.getByTestId("server-signed-in")).toContainText(READER);
    await expect(page.getByTestId("server-signed-in")).toContainText(`id-${READER}`);
    for (const role of READER_ROLES) await expect(page.getByTestId("server-roles")).toContainText(role);
    await expect(page.getByLabel("bearer token")).toHaveCount(0);

    // Run and the Studio are not offered here either.
    await expect(page.locator("nav.top-nav").getByRole("link")).toHaveText(["catalog", "history", "audit"]);
    await page.goto(`./#/run/${LENDING[0]}`);
    await expect(page.getByTestId("needs-launcher")).toBeVisible();

    await expect(page.getByRole("alert")).toHaveCount(0);
    expect(failures).toEqual([]);
    expect(calls).toEqual([]);
  });

  test("a new tab signs in again; sign out ends the sign-in at the provider and comes back to the sign-in screen, the pass gone", async ({ page, context }) => {
    await facing(page);
    await page.goto("./");
    await signInAs(page, READER);
    await expect(rows(page).first()).toBeVisible({ timeout: 30_000 });
    const before = await kept(page);

    // The pass is the tab's: another tab opens on the sign-in screen.
    const tab = await context.newPage();
    await tab.goto("./#/runs");
    await expect(tab.getByTestId("sign-in-provider")).toBeVisible({ timeout: 30_000 });
    expect(await kept(tab)).toBeNull();
    await tab.close();

    // Sign out: by way of the provider, which ends its own session, back to the page, on the sign-in screen.
    const left: string[] = [];
    page.on("request", (request) => { if (request.url().startsWith(`${ISSUER}/logout?`)) left.push(request.url()); });
    await page.getByTestId("sign-out").click();
    await expect(page.getByTestId("sign-in-provider")).toBeVisible({ timeout: 30_000 });
    expect(page.url()).toBe(HOSTED_PAGE);
    await expect(page.getByTestId("sign-in-problem")).toHaveCount(0);
    await expect(page.getByTestId("signed-in")).toHaveCount(0);
    await expect(rows(page)).toHaveCount(0);
    expect(await kept(page)).toBeNull();
    expect(left).toHaveLength(1);
    expect(new URL(left[0]).searchParams.get("post_logout_redirect_uri")).toBe(HOSTED_PAGE);
    // Loaded again, still signed out; and the renewal token the tab held renews nothing at the provider any more.
    await page.reload();
    await expect(page.getByTestId("sign-in-provider")).toBeVisible({ timeout: 30_000 });
    const renewed = await page.request.post(`${ISSUER}/token`, { form: { grant_type: "refresh_token", refresh_token: before!.renewal!, client_id: "aip" } });
    expect(renewed.status()).toBe(400);
  });

  test("a pass that runs out is renewed without the person noticing", async ({ page }) => {
    const sent = renewals(page);
    await facing(page);
    await page.goto("./");
    // tim's passes last a few seconds.
    await signInAs(page, SHORT);
    await expect(rows(page).first()).toBeVisible({ timeout: 30_000 });
    const first = await kept(page);
    // Long enough for the pass to have run out: the server would refuse it now.
    await page.waitForTimeout((SHORT_LIFETIME + 1.5) * 1000);
    const stale = await page.request.get(`${ACCESS_SERVER}/catalog`, { headers: { Authorization: `Bearer ${first!.pass}` } });
    expect(stale.status()).toBe(401);

    // The next page opens all the same: the pass was renewed before the call, with nothing shown.
    await page.goto(`./#/p/${LENDING[0]}`);
    await expect(page.getByRole("heading", { level: 1 })).toContainText(LENDING[0], { timeout: 30_000 });
    await expect(page.getByTestId("steps").locator("svg").first()).toBeVisible();
    await expect(screen(page)).toHaveCount(0);
    await expect(page.getByRole("alert")).toHaveCount(0);
    await expect(page.getByTestId("signed-in-user")).toHaveText(SHORT);
    expect(sent.length).toBeGreaterThanOrEqual(1);
    const second = await kept(page);
    expect(second!.pass).not.toBe(first!.pass);
    expect(second!.renewal).not.toBe(first!.renewal);

    // And again, later, on another page.
    await page.waitForTimeout((SHORT_LIFETIME + 1.5) * 1000);
    const before = sent.length;
    await page.locator("nav.top-nav").getByRole("link", { name: "catalog", exact: true }).click();
    await expect(rows(page).first()).toBeVisible({ timeout: 30_000 });
    await expect(page.getByRole("alert")).toHaveCount(0);
    expect(sent.length).toBeGreaterThan(before);
  });

  test("a pass the server refuses is renewed and the call sent once more; when the provider no longer renews it, the screen says so", async ({ page }) => {
    const sent = renewals(page);
    await facing(page);
    await page.goto("./#/server");
    await signInAs(page, READER);
    const first = await kept(page);
    expect(sent).toHaveLength(0);

    // The server refuses the pass once (revoked, or its clock is ahead of the browser's), though it has minutes left.
    let refused = 0;
    await page.route(`${ACCESS_SERVER}/catalog`, async (route) => {
      if (refused > 0) return route.continue();
      refused += 1;
      await route.fulfill({ status: 401, contentType: "application/json", headers: { "access-control-allow-origin": "*" },
                            body: JSON.stringify({ error: { kind: "expired_token", message: "the pass has expired" } }) });
    });
    await page.locator("nav.top-nav").getByRole("link", { name: "catalog", exact: true }).click();
    await expect(rows(page).first()).toBeVisible({ timeout: 30_000 });
    expect(refused).toBe(1);
    expect(sent).toHaveLength(1);
    // (The provider gives a new renewal token with each pass; the pass itself may read the same within a second.)
    expect((await kept(page))!.renewal).not.toBe(first!.renewal);
    await expect(page.getByRole("alert")).toHaveCount(0);
    await expect(page.getByTestId("signed-in-user")).toHaveText(READER);

    // An administrator signs ana out at the provider: the next refusal cannot be renewed, and the page says so on
    // the sign-in screen, not with a list of refusals.
    await page.route(`${ISSUER}/token`, (route) => route.fulfill({
      status: 400, contentType: "application/json", headers: { "access-control-allow-origin": "*" },
      body: JSON.stringify({ error: "invalid_grant", error_description: "the renewal token was revoked" }) }));
    await page.route(`${ACCESS_SERVER}/runs*`, (route) => route.fulfill({
      status: 401, contentType: "application/json", headers: { "access-control-allow-origin": "*" },
      body: JSON.stringify({ error: { kind: "expired_token", message: "the pass has expired" } }) }));
    await page.locator("nav.top-nav").getByRole("link", { name: "history", exact: true }).click();
    await expect(page.getByTestId("sign-in-provider")).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("sign-in-problem")).toHaveText(
      "signed out: the identity provider no longer renews this sign-in (the renewal token was revoked). Sign in again");
    await expect(page.getByTestId("signed-in")).toHaveCount(0);
    expect(await kept(page)).toBeNull();
    await expect(page.getByTestId("sign-in-start")).toBeEnabled();
  });

  test("a sign-in the person refuses, and one that comes back with another state, each show a sentence on the sign-in screen", async ({ page }) => {
    const exchanges: string[] = [];
    page.on("request", (request) => { if (request.url() === `${ISSUER}/token`) exchanges.push(request.postData() ?? ""); });
    await facing(page);
    await page.goto("./#/audit");
    await toProvider(page);
    await page.locator('button[name="deny"]').click();
    await expect(page.getByTestId("sign-in-provider")).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("sign-in-problem")).toHaveText("the identity provider refused the sign-in: the person refused the sign-in");
    expect(page.url()).toBe(`${HOSTED_PAGE}#/audit`);
    await expect(page.getByTestId("signed-in")).toHaveCount(0);
    expect(await kept(page)).toBeNull();

    // The provider's answer comes back with a state that is not the one this page sent: the code is not used.
    await toProvider(page);
    await page.locator('input[name="state"]').evaluate((input: HTMLInputElement) => { input.value = "someone-elses"; });
    await page.locator(`button[name="user"][value="${READER}"]`).click();
    await expect(page.getByTestId("sign-in-provider")).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("sign-in-problem")).toHaveText(
      "the sign-in that came back is not the one this page started (its state does not match), so it was not used: sign in again");
    expect(page.url()).toBe(`${HOSTED_PAGE}#/audit`);
    expect(await kept(page)).toBeNull();

    // So does a link with a code in it that this tab never asked for.
    await page.goto(`${HOSTED_PAGE}?code=not-this-tabs&state=nor-this`);
    await expect(page.getByTestId("sign-in-problem")).toContainText("is not the one this page started", { timeout: 30_000 });
    expect(page.url()).toBe(HOSTED_PAGE);
    expect(exchanges).toEqual([]);

    // And signing in after all still works.
    await signInAs(page, READER);
    await expect(page.getByTestId("signed-in-roles")).toHaveText(READER_ROLES.join(", "));
  });
});

test("a console.json that names no server says so, in place of a page", async ({ page }) => {
  await page.route("**/console.json", (route) => route.fulfill({ contentType: "application/json", body: JSON.stringify({ address: SERVER }) }));
  await page.goto("./");
  await expect(page.getByRole("alert")).toContainText('console.json must name the AIP server: {"server": "https://..."}', { timeout: 30_000 });
});

import { expect, test, type Page } from "@playwright/test";
import { ACCESS_SERVER, ACCESS_STORE, BUILTINS, HR, ISSUER, LENDING, RUNNER, RUNNER_ROLES, accessAip } from "./aip";
import { pausedAt, runIdOf, start } from "./pages";

// The console on one's own machine against a server with an identity provider (aip#55): a real `aip server` whose
// `[access]` names a stand-in provider, and this console's `aip`, which signs in to it with `aip login`. The page
// asks the launcher for the pass of whoever is signed in (`GET /console/pass`), sends it on its own calls, and shows
// what the server answers: the lists the caller's roles allow, and a refusal as the server's sentence.
//
// The tests run in order and share the sign-in: nobody at first, then zach, who holds `aip:run:lending_*`.

const names = (page: Page) => page.getByTestId("catalog-row").evaluateAll((rows) => rows.map((row) => row.getAttribute("data-name")).sort());

test("with nobody signed in the page says to run `aip login`, and goes on once someone has", async ({ page }) => {
  try { accessAip(["logout"]); } catch { /* nobody was */ }
  await page.goto("./");
  const notice = page.getByTestId("sign-in");
  await expect(notice).toBeVisible({ timeout: 30_000 });
  await expect(notice).toContainText("Nobody is signed in");
  await expect(notice).toContainText(`${ACCESS_SERVER} uses an identity provider (${ISSUER})`);
  await expect(notice).toContainText("run aip login in a terminal on this machine");
  await expect(notice.getByTestId("sign-in-problem")).toHaveText("not signed in: run aip login");
  await expect(page.getByTestId("signed-in")).toHaveCount(0);
  await expect(page.getByTestId("catalog-row")).toHaveCount(0);
  // Every page says so, not the catalog alone; the server's page says where to sign in.
  await page.goto("./#/audit");
  await expect(notice).toBeVisible();
  await page.goto("./#/server");
  await expect(page.getByTestId("issuer")).toHaveText(ISSUER);
  await expect(page.getByTestId("server-signed-in")).toContainText("nobody: run aip login");
  await expect(page.getByTestId("server-store")).toContainText("unknown: the server does not say");   // not to a stranger
  await expect(page.getByLabel("bearer token")).toHaveCount(0);

  // The person signs in with the command (the stand-in provider approves the code as zach), and the page, asked to
  // try again, asks the launcher again: no reload.
  await page.goto("./#/");
  await expect(notice).toBeVisible();
  expect(accessAip(["login"])).toContain(`signed in to ${ACCESS_SERVER} as ${RUNNER}`);
  await notice.getByTestId("sign-in-again").click();
  await expect(page.getByTestId("catalog-row").first()).toBeVisible({ timeout: 30_000 });
  await expect(notice).toHaveCount(0);
  await expect(page.getByTestId("signed-in-user")).toHaveText(RUNNER);
});

test("signed in as a runner of lending_*: the header says who and with which roles, the catalog holds the lending procedures and the built-ins", async ({ page }) => {
  await page.goto("./");
  await expect(page.getByTestId("catalog-row").first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("signed-in-user")).toHaveText(RUNNER);
  await expect(page.getByTestId("signed-in-roles")).toHaveText(RUNNER_ROLES.join(", "));
  // What the server returns: the procedures zach may run and the four everyone signed in may, and not HR's.
  expect(await names(page)).toEqual([...BUILTINS, ...LENDING].sort());
  await expect(page.locator(`[data-testid="catalog-row"][data-name="${HR}"]`)).toHaveCount(0);

  // A procedure zach may see opens; one of another team's is refused in the server's words, naming the role.
  await page.goto(`./#/p/${LENDING[0]}`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText(LENDING[0], { timeout: 30_000 });
  await page.goto(`./#/p/${HR}`);
  await expect(page.getByRole("alert")).toContainText(`forbidden: ${RUNNER} may not see the procedure '${HR}'`, { timeout: 30_000 });
  await expect(page.getByRole("alert")).toContainText(`aip:run:${HR}`);

  await page.goto("./#/server");
  await expect(page.getByTestId("server-signed-in")).toContainText(RUNNER);
  await expect(page.getByTestId("server-roles")).toContainText(RUNNER_ROLES[0]);
  await expect(page.getByTestId("server-store")).toContainText(`relate file ${ACCESS_STORE}`);   // to someone signed in
});

test("the audit page shows the refusal in words: a runner may not ask the audit queries", async ({ page }) => {
  await page.goto("./#/audit");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Audit");
  await expect(page.getByRole("alert")).toHaveText(
    `forbidden: ${RUNNER} may not ask the audit queries or export runs: that needs an \`aip:audit:\` role, such as \`aip:audit:*\``, { timeout: 30_000 });
  await expect(page.getByTestId("audit-query")).toHaveCount(0);
  // The filter's list of procedures is what the catalog returned to zach.
  await expect(page.getByTestId("audit-filters").getByLabel("procedure").locator(`option[value="${LENDING[0]}"]`)).toHaveCount(1);
  await expect(page.getByTestId("audit-filters").getByLabel("procedure").locator(`option[value="${HR}"]`)).toHaveCount(0);
});

test("a run started from the page is the signed-in person's: the server records it under their name", async ({ page }) => {
  // The launcher's `aip` carries the same sign-in, so the run is recorded as zach, whose own run zach may read.
  await start(page, LENDING[0], { request: "A note." });
  await pausedAt(page, "draft");
  const id = await runIdOf(page);
  await page.goto(`./#/runs/${id}`);
  await expect(page.getByTestId("run-user")).toHaveText(RUNNER, { timeout: 30_000 });
  await expect(page.getByTestId("run-user")).toHaveAttribute("title", `id id-${RUNNER}`);
});

test("a call answered 401 asks the launcher for the pass again and is sent once more", async ({ page }) => {
  // The pass the page holds has run out, as far as the server's first answer goes; the launcher's is current.
  let refused = 0;
  const passes: string[] = [];
  await page.route(`${ACCESS_SERVER}/catalog`, async (route) => {
    if (route.request().method() !== "GET" || refused > 0) return route.continue();
    refused += 1;
    await route.fulfill({ status: 401, contentType: "application/json", headers: { "access-control-allow-origin": "*" },
                          body: JSON.stringify({ error: { kind: "expired_token", message: "the pass has expired" } }) });
  });
  page.on("request", (request) => { if (new URL(request.url()).pathname === "/console/pass") passes.push(request.url()); });
  await page.goto("./");
  await expect(page.getByTestId("catalog-row").first()).toBeVisible({ timeout: 30_000 });
  expect(refused).toBe(1);
  expect(passes.length).toBeGreaterThanOrEqual(2);       // at the start, and after the 401
  await expect(page.getByRole("alert")).toHaveCount(0);
  await expect(page.getByTestId("signed-in-user")).toHaveText(RUNNER);
});

test("signed out again, the page says so in place of a list of refusals", async ({ page }) => {
  await page.goto("./");
  await expect(page.getByTestId("catalog-row").first()).toBeVisible({ timeout: 30_000 });
  expect(accessAip(["logout"])).toContain(`signed out of ${ACCESS_SERVER}`);
  // The page still holds a pass the server accepts until it runs out; asked for a new one, it learns nobody is signed in.
  await page.reload();
  await expect(page.getByTestId("sign-in")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("signed-in")).toHaveCount(0);
});

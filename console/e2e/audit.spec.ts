import { expect, test } from "@playwright/test";
import { AGENT, BILLING, FIXED, resume, run } from "./aip";

// Audit: the server's named queries over the record and the catalog (aip docs/server-design.md, Audit),
// each shown as a list, with the queries' parameters as filters.

const ids: Record<string, string> = {};

test.beforeAll(() => {
  const who = { agent: "auditor", session: "audit-s1" };
  // A check that fires, and a loop that goes round twice because an aggregation did not hold.
  ids.fired = run(BILLING, { message: "Was that two charges? [calm] [unsure]" }, who).run_id as string;
  let paused = run(FIXED, { request: "A note." }, who);
  paused = resume(paused.run_id as string, { work: "Oi. [break:courteous]" }, who);
  ids.loop = resume(paused.run_id as string, { work: "Dear customer." }, who).run_id as string;
});

const query = (name: string) => `[data-testid="audit-query"][data-query="${name}"]`;

test("the built-in queries answer from the runs and the catalog", async ({ page }) => {
  await page.goto("./#/audit");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Audit");
  for (const name of ["confidence-fired", "failing-aggregations", "model-answers", "failing-scripts", "untaken-branches", "repeated-cycles",
                      "agent-routes", "missing-fields", "empty-results", "unused-data", "cycles"]) {
    await expect(page.locator(query(name))).toHaveAttribute("data-state", "rows", { timeout: 30_000 });
  }

  // The fired check, with the run it sent elsewhere one click away.
  const fired = page.locator(query("confidence-fired")).locator(`[data-testid="audit-row"][data-name="${BILLING}"][data-reason="below"]`);
  await expect(fired).toHaveAttribute("data-route", "by_tone");
  await expect(fired.getByTestId("run-ids")).toContainText(ids.fired);

  // The route an agent steers, off the graph: no run needed.
  await expect(page.locator(query("agent-routes")).locator(`[data-testid="audit-row"][data-name="${AGENT}"]`)).toContainText("by_tone");
  await expect(page.locator(query("failing-aggregations")).locator(`[data-testid="audit-row"][data-name="${FIXED}"]`)).toContainText("all_hold");

  // A query that cannot run without a parameter says which, and runs once it has it.
  const lineage = page.locator(query("lineage"));
  await expect(lineage).toHaveAttribute("data-state", "needs");
  await expect(lineage.getByTestId("needs")).toContainText("key");
  await page.getByTestId("audit-filters").getByLabel("procedure").selectOption(FIXED);
  await page.getByTestId("audit-filters").getByLabel("key", { exact: true }).fill("check_summary");
  await expect(lineage).toHaveAttribute("data-state", "rows", { timeout: 30_000 });
  await expect(lineage).toContainText("policy_check");
});

test("the filters are the queries' parameters: an agent nobody is leaves the run queries empty", async ({ page }) => {
  await page.goto("./#/audit");
  await expect(page.locator(query("confidence-fired")).getByTestId("audit-row").first()).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("audit-filters").getByLabel("agent", { exact: true }).fill("nobody-at-all");
  await expect(page.locator(query("confidence-fired")).getByTestId("no-rows")).toBeVisible({ timeout: 30_000 });
  await expect(page.locator(query("model-answers")).getByTestId("no-rows")).toBeVisible();
  // The catalog queries do not read runs: they still answer.
  await expect(page.locator(query("cycles")).getByTestId("audit-row").first()).toBeVisible();

  await page.getByTestId("audit-filters").getByLabel("agent", { exact: true }).fill("auditor");
  await expect(page.locator(query("confidence-fired")).getByTestId("run-ids")).toContainText(ids.fired);
});

test("the page keeps no query of one's own: there is no form to add one", async ({ page }) => {
  await page.goto("./#/audit");
  await expect(page.locator(query("confidence-fired"))).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("add-query")).toHaveCount(0);
  await expect(page.getByTestId("remove-query")).toHaveCount(0);
});

// On a server with an identity provider (aip#55) an answer may cover less than was asked, and says what; a query the
// caller's roles do not allow is refused in words. The server here is open, so the two replies are put in its place.
test("a query says which procedures it covered, and a refusal is the server's sentence", async ({ page }) => {
  const sentence = "ada may not read other users' runs of any procedure matching 'hr_*': that needs an `aip:audit:` role that covers one, such as `aip:audit:hr_*`";
  await page.route("**/audit/cycles*", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, headers: { ...response.headers(), "x-aip-covered": `${BILLING}, ${FIXED}`, "access-control-expose-headers": "X-AIP-Covered" } });
  });
  await page.route("**/audit/model-answers*", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ status: 403, contentType: "application/json", headers: { "access-control-allow-origin": response.headers()["access-control-allow-origin"] ?? "*" },
                          body: JSON.stringify({ error: { kind: "forbidden", message: sentence, needs: ["aip:audit:hr_*"], procedure: "hr_*" } }) });
  });
  await page.goto("./#/audit");
  const cycles = page.locator(query("cycles"));
  await expect(cycles.getByTestId("covered")).toHaveText(`Covers ${BILLING}, ${FIXED}: the procedures asked about that you may audit.`, { timeout: 30_000 });
  await expect(cycles.getByTestId("audit-row").first()).toBeVisible();
  await expect(page.locator(query("model-answers")).getByRole("alert")).toHaveText(`forbidden: ${sentence}`);
  await expect(page.locator(query("confidence-fired")).getByTestId("covered")).toHaveCount(0);
});

// A hosted page's own sign-in at the identity provider (src/api/browser.ts), over a stand-in provider, a stand-in
// tab and a stand-in sessionStorage: no browser. The real flow, through the provider's page, is e2e/hosted.spec.ts.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { test } from "node:test";
import { BrowserSignIn, NEEDS_HTTPS, PASS_KEY, SCOPE, SIGNING_IN_KEY, redirectAddress, type Crypt, type KeptPass } from "../src/api/browser.ts";
import { SignIn } from "../src/api/signin.ts";

const SERVER = "https://aip.test";
const ISSUER = "https://id.test/realms/aip";
const PAGE = "https://console.test/team/console/";
const ACCESS = { issuer: ISSUER, client_id: "aip" };

/** A pass that reads as one: three parts, the middle one a body with `exp`. */
const pass = (name: string, exp = 2_000_000_000) => `h.${Buffer.from(JSON.stringify({ preferred_username: name, exp })).toString("base64url")}.s`;

function world(options: { address?: string; lifetime?: number; endSession?: boolean; secure?: boolean; renewalTokens?: boolean } = {}) {
  const { lifetime = 300, endSession = true, secure = true, renewalTokens = true } = options;
  const kept = new Map<string, string>();
  const storage = { getItem: (key: string) => kept.get(key) ?? null, setItem: (key: string, value: string) => { kept.set(key, value); }, removeItem: (key: string) => { kept.delete(key); } };
  const tab = { address: options.address ?? `${PAGE}#/runs`, left: [] as string[] };
  let now = 1_000_000;
  let down = false;
  let issued = 0;
  const codes = new Map<string, { challenge: string; redirect: string }>();
  const renewals = new Set<string>();
  const asked: string[] = [];
  const issue = () => {
    issued += 1;
    const renewal = `renewal-${issued}`;
    if (renewalTokens) renewals.add(renewal);
    return { access_token: pass(`ana-${issued}`), id_token: "id-token", expires_in: lifetime, ...(renewalTokens ? { refresh_token: renewal } : {}) };
  };
  const reply = (status: number, body: unknown) => ({ ok: status < 400, status, json: async () => body });
  const fetcher = async (url: string, init?: { method?: string; headers?: Record<string, string>; body?: string }) => {
    if (down) throw new Error("connection refused");
    if (url === `${ISSUER}/.well-known/openid-configuration`) {
      asked.push("discovery");
      return reply(200, { authorization_endpoint: `${ISSUER}/authorize`, token_endpoint: `${ISSUER}/token`, ...(endSession ? { end_session_endpoint: `${ISSUER}/logout` } : {}) });
    }
    assert.equal(url, `${ISSUER}/token`);
    assert.equal(init?.method, "POST");
    assert.equal(init?.headers?.["Content-Type"], "application/x-www-form-urlencoded");
    const form = Object.fromEntries(new URLSearchParams(init?.body ?? ""));
    asked.push(form.grant_type);
    if (form.grant_type === "authorization_code") {
      const code = codes.get(form.code);
      codes.delete(form.code);
      const challenge = createHash("sha256").update(form.code_verifier).digest("base64url");
      if (!code || code.challenge !== challenge || code.redirect !== form.redirect_uri || form.client_id !== "aip") return reply(400, { error: "invalid_grant", error_description: "the code or its verifier is wrong" });
      return reply(200, issue());
    }
    if (!renewals.delete(form.refresh_token)) return reply(400, { error: "invalid_grant", error_description: "the renewal token was revoked" });
    return reply(200, issue());
  };
  const crypt: Crypt = secure ? (globalThis.crypto as unknown as Crypt) : { getRandomValues: (array) => globalThis.crypto.getRandomValues(array) };
  const source = new BrowserSignIn({
    server: SERVER, access: () => ACCESS, kept: storage, fetch: fetcher, crypt, now: () => now,
    tab: { address: () => tab.address, leave: (url) => { tab.left.push(url); }, settle: (url) => { tab.address = url; } },
  });
  /** The provider's page: the person signs in (or refuses), and the browser comes back to the page. */
  const provider = (decision: "sign in" | "refuse" = "sign in", change: (back: URL) => void = () => {}) => {
    const to = new URL(tab.left.at(-1)!);
    const q = to.searchParams;
    const back = new URL(q.get("redirect_uri")!);
    back.searchParams.set("state", q.get("state")!);
    if (decision === "refuse") {
      back.searchParams.set("error", "access_denied");
      back.searchParams.set("error_description", "the person refused the sign-in");
    } else {
      codes.set("code-1", { challenge: q.get("code_challenge")!, redirect: q.get("redirect_uri")! });
      back.searchParams.set("code", "code-1");
    }
    change(back);
    tab.address = back.toString();
    return to;
  };
  const keptPass = () => JSON.parse(kept.get(PASS_KEY) ?? "null") as KeptPass | null;
  return { source, tab, kept, asked, provider, keptPass, pass: (seconds: number) => { now += seconds * 1000; }, stop: () => { down = true; }, start: () => { down = false; },
           revoke: () => renewals.clear() };
}

test("the redirect address is the page's own, with no query, no # and no index.html", () => {
  assert.equal(redirectAddress("https://console.test/team/console/#/runs?name=x"), PAGE);
  assert.equal(redirectAddress("https://console.test/team/console/index.html?code=1&state=2#/p/x"), PAGE);
  assert.equal(redirectAddress("http://localhost:5177/"), "http://localhost:5177/");
  assert.equal(redirectAddress("https://console.test/console"), "https://console.test/console");
});

test("nobody signed in: no pass and nothing to say, and nothing is asked of the provider", async () => {
  const { source, asked } = world();
  assert.deepEqual(await source.current(), { pass: null, message: "" });
  assert.equal(source.stale(), false);
  assert.deepEqual(asked, []);
});

test("sign in: to the provider with a challenge and a state, back with a code, and the pass is kept for the tab", async () => {
  const { source, tab, kept, asked, provider, keptPass } = world();
  await source.begin();
  const to = provider();
  assert.equal(to.origin + to.pathname, `${ISSUER}/authorize`);
  const q = to.searchParams;
  assert.deepEqual([q.get("response_type"), q.get("client_id"), q.get("redirect_uri"), q.get("scope"), q.get("code_challenge_method")],
                   ["code", "aip", PAGE, SCOPE, "S256"]);
  assert.match(q.get("code_challenge")!, /^[A-Za-z0-9_-]{43}$/);
  assert.match(q.get("state")!, /^[A-Za-z0-9_-]{20,}$/);
  // The verifier stays in the tab; the provider sees only its hash.
  const started = JSON.parse(kept.get(SIGNING_IN_KEY)!) as { verifier: string; state: string; back: string };
  assert.equal(started.state, q.get("state"));
  assert.equal(createHash("sha256").update(started.verifier).digest("base64url"), q.get("code_challenge"));
  assert.ok(!to.toString().includes(started.verifier));

  assert.deepEqual(await source.current(), { pass: pass("ana-1") });
  assert.deepEqual(asked, ["discovery", "authorization_code"]);
  // The address is the page the person asked for, with the code gone; the trip's notes are gone too.
  assert.equal(tab.address, `${PAGE}#/runs`);
  assert.equal(kept.has(SIGNING_IN_KEY), false);
  assert.deepEqual(keptPass(), { server: SERVER, issuer: ISSUER, pass: pass("ana-1"), renewal: "renewal-1", id: "id-token", issued: 1_000_000, expires: 1_300_000 });
  // Asked again, the same pass, with nothing asked of the provider.
  assert.deepEqual(await source.current(), { pass: pass("ana-1") });
  assert.deepEqual(asked, ["discovery", "authorization_code"]);
});

test("a refused sign-in, a state that is not this page's and a code the provider refuses each say why", async () => {
  let w = world();
  await w.source.begin();
  w.provider("refuse");
  assert.deepEqual(await w.source.current(), { pass: null, message: "the identity provider refused the sign-in: the person refused the sign-in" });
  assert.equal(w.tab.address, `${PAGE}#/runs`);
  assert.equal(w.kept.has(PASS_KEY), false);
  // The sentence stays until a new sign-in starts.
  assert.equal((await w.source.current()).message, "the identity provider refused the sign-in: the person refused the sign-in");

  w = world();
  await w.source.begin();
  w.provider("sign in", (back) => back.searchParams.set("state", "someone-elses"));
  const wrong = await w.source.current();
  assert.equal(wrong.pass, null);
  assert.match(wrong.message!, /is not the one this page started \(its `state` does not match\)/);
  assert.ok(!w.asked.includes("authorization_code"), "the code is not exchanged");
  assert.equal(w.tab.address, `${PAGE}#/runs`);

  // A code with no sign-in started in this tab (a link someone was sent).
  w = world({ address: `${PAGE}?code=stolen&state=x` });
  assert.match((await w.source.current()).message!, /is not the one this page started/);
  assert.equal(w.tab.address, PAGE);

  w = world();
  await w.source.begin();
  w.provider("sign in", (back) => back.searchParams.set("code", "not-a-code"));
  assert.deepEqual(await w.source.current(), { pass: null, message: "the identity provider signed you in and then gave this page no pass: the code or its verifier is wrong" });
});

test("a pass about to run out is renewed before the call, and one the server refused whatever its expiry says", async () => {
  const w = world();
  await w.source.begin();
  w.provider();
  await w.source.current();
  w.pass(269);
  assert.equal(w.source.stale(), false);
  w.pass(2);                                   // under 30 seconds left
  assert.equal(w.source.stale(), true);
  assert.deepEqual(await w.source.current(), { pass: pass("ana-2") });
  assert.equal(w.keptPass()?.renewal, "renewal-2");
  assert.equal(w.source.stale(), false);
  // The server answered 401 to a pass that looks good: renewed all the same.
  assert.deepEqual(await w.source.current(true), { pass: pass("ana-3") });
  assert.deepEqual(w.asked, ["discovery", "authorization_code", "refresh_token", "refresh_token"]);
});

test("a short pass is renewed in the last quarter of its life", async () => {
  const w = world({ lifetime: 4 });
  await w.source.begin();
  w.provider();
  await w.source.current();
  w.pass(2.9);
  assert.equal(w.source.stale(), false);
  w.pass(0.2);
  assert.equal(w.source.stale(), true);
});

test("a renewal the provider refuses signs the tab out with why; a provider that does not answer signs nobody out", async () => {
  const w = world();
  await w.source.begin();
  w.provider();
  await w.source.current();
  w.pass(280);
  w.stop();
  // Still good for 20 seconds: used while it lasts.
  assert.deepEqual(await w.source.current(), { pass: pass("ana-1") });
  w.pass(30);
  const out = await w.source.current();
  assert.equal(out.pass, null);
  assert.match(out.message!, /^the pass ran out and could not be renewed: /);
  assert.ok(w.kept.has(PASS_KEY), "kept: the provider may answer again");
  w.start();
  assert.deepEqual(await w.source.current(), { pass: pass("ana-2") });

  w.revoke();
  w.pass(300);
  assert.deepEqual(await w.source.current(), { pass: null, message: "signed out: the identity provider no longer renews this sign-in (the renewal token was revoked). Sign in again" });
  assert.equal(w.kept.has(PASS_KEY), false);
});

test("a provider that gives no renewal token: the pass is used until it runs out, then the tab is signed out", async () => {
  const w = world({ renewalTokens: false });
  await w.source.begin();
  w.provider();
  assert.deepEqual(await w.source.current(), { pass: pass("ana-1") });
  w.pass(290);
  assert.equal(w.source.stale(), false);
  assert.deepEqual(await w.source.current(), { pass: pass("ana-1") });
  w.pass(20);
  assert.match((await w.source.current()).message!, /^signed out: the pass ran out and the identity provider gave no token to renew it with/);
  assert.equal(w.kept.has(PASS_KEY), false);
});

test("signing out forgets the sign-in and ends the provider's session, coming back to the page", async () => {
  const w = world();
  await w.source.begin();
  w.provider();
  await w.source.current();
  assert.equal(await w.source.signOut(), true);
  assert.equal(w.kept.has(PASS_KEY), false);
  const to = new URL(w.tab.left.at(-1)!);
  assert.equal(to.origin + to.pathname, `${ISSUER}/logout`);
  assert.deepEqual([to.searchParams.get("client_id"), to.searchParams.get("id_token_hint"), to.searchParams.get("post_logout_redirect_uri")], ["aip", "id-token", PAGE]);
  assert.deepEqual(await w.source.current(), { pass: null, message: "" });

  // A provider with nowhere to end its session: the tab forgets, and the browser stays.
  const quiet = world({ endSession: false });
  await quiet.source.begin();
  quiet.provider();
  await quiet.source.current();
  assert.equal(await quiet.source.signOut(), false);
  assert.equal(quiet.kept.has(PASS_KEY), false);
  assert.equal(quiet.tab.left.length, 1);
});

test("a page on plain http cannot sign in, and says so", async () => {
  const w = world({ secure: false });
  await assert.rejects(w.source.begin(), new Error(NEEDS_HTTPS));
  assert.equal(w.tab.left.length, 0);
});

test("a sign-in kept for another server is not this page's", async () => {
  const w = world();
  w.kept.set(PASS_KEY, JSON.stringify({ server: "https://other.test", issuer: ISSUER, pass: pass("eve"), renewal: "r", id: null, issued: 0, expires: null }));
  assert.deepEqual(await w.source.current(), { pass: null, message: "" });
});

test("behind the page's sign-in: the header's pass follows the browser's, and sign-out leaves nobody", async () => {
  const w = world();
  const fetcher = async (url: string, init?: { headers?: Record<string, string> }) => {
    const reply = (status: number, body: unknown) => ({ ok: status < 400, status, json: async () => body });
    if (url === `${SERVER}/health`) return reply(200, { access: ACCESS });
    return init?.headers?.Authorization ? reply(200, { user: "ana", user_id: "id-ana", roles: ["aip:audit:lending_*"] }) : reply(401, {});
  };
  const signIn = new SignIn(SERVER, w.source, fetcher);
  await signIn.start();
  // Nobody yet, and nothing to say about it.
  assert.deepEqual(signIn.snapshot(), { access: ACCESS, pass: null, who: null, problem: "" });
  assert.equal(signIn.stale(), false);
  await w.source.begin();
  w.provider();
  await signIn.start();
  assert.equal(signIn.snapshot().pass, pass("ana-1"));
  assert.equal(signIn.snapshot().who?.user, "ana");
  w.pass(280);
  assert.equal(signIn.stale(), true);
  assert.equal(await signIn.renew(), pass("ana-2"));
  assert.equal(await signIn.refused(), pass("ana-3"));
  await signIn.signOut();
  assert.deepEqual(signIn.snapshot(), { access: ACCESS, pass: null, who: null, problem: null });
  assert.equal(w.kept.has(PASS_KEY), false);
  assert.equal(signIn.stale(), false);
});

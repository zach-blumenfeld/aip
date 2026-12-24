// The hosted page's sign-in to a server with tokens (src/api/token.ts), over a stand-in server and a stand-in for
// the browser's storage: no browser.
import assert from "node:assert/strict";
import { test } from "node:test";
import { TOKEN_KEY, TokenSignIn, allowsText } from "../src/api/token.ts";

const SERVER = "http://aip.test";
const EVERYTHING = ["publish", "read", "run"];

/** A server that knows the tokens in `known` (none: an open server), and what a browser keeps. */
function world(known: Record<string, { user: string | null; scopes: string[] }> | null, kept: Record<string, string> = {}) {
  const asked: (string | null)[] = [];
  let answer: "serve" | "down" | "old" = "serve";
  const storage = {
    getItem: (key: string) => kept[key] ?? null,
    setItem: (key: string, value: string) => { kept[key] = value; },
    removeItem: (key: string) => { delete kept[key]; },
  };
  const fetcher = async (url: string, init?: { headers?: Record<string, string> }) => {
    assert.equal(url, `${SERVER}/whoami`);
    const sent = init?.headers?.Authorization ?? null;
    asked.push(sent);
    if (answer === "down") throw new Error("connection refused");
    const reply = (status: number, body: unknown) => ({ ok: status < 400, status, json: async () => body });
    if (answer === "old") return reply(404, { detail: "Not Found" });
    if (known === null) return reply(200, { user: null, user_id: null, roles: null, scopes: EVERYTHING });
    if (sent === null) return reply(401, { error: { kind: "missing_token", message: "a bearer token is required" } });
    const who = known[sent.replace("Bearer ", "")];
    return who ? reply(200, { ...who, user_id: null, roles: null })
               : reply(401, { error: { kind: "invalid_token", message: "the bearer token is not recognised" } });
  };
  return { signIn: new TokenSignIn(SERVER, storage, fetcher), asked, kept, be: (how: typeof answer) => { answer = how; } };
}

const TOKENS = { "t-zach": { user: "zach", scopes: EVERYTHING }, "t-read": { user: null, scopes: ["read"] } };

test("an open server: nothing to sign in to", async () => {
  const { signIn, asked } = world(null);
  await signIn.start();
  assert.deepEqual(signIn.snapshot(), { status: "open", who: { user: null, scopes: EVERYTHING }, problem: null });
  assert.deepEqual(asked, [null]);
  assert.equal(signIn.token(), "");
});

test("a server with tokens and none kept: signed out, with nothing to complain of", async () => {
  const { signIn } = world(TOKENS);
  assert.equal(signIn.snapshot().status, "unknown");
  await signIn.start();
  assert.deepEqual(signIn.snapshot(), { status: "out", who: null, problem: null });
});

test("a token the server accepts is kept, and says whose it is and what it allows", async () => {
  const { signIn, kept, asked } = world(TOKENS);
  let told = 0;
  signIn.subscribe(() => { told += 1; });
  await signIn.start();
  assert.equal(await signIn.signIn("  t-zach\n"), true, "what was pasted, trimmed");
  assert.deepEqual(signIn.snapshot(), { status: "in", who: { user: "zach", scopes: EVERYTHING }, problem: null });
  assert.equal(kept[TOKEN_KEY], "t-zach");
  assert.equal(signIn.token(), "t-zach");
  assert.deepEqual(asked, [null, "Bearer t-zach"]);
  assert.ok(told >= 2, "the header hears of it");
  assert.equal(allowsText(signIn.snapshot().who), "may read, record runs and publish");
});

test("a token the server refuses is not kept, and the screen has the server's sentence", async () => {
  const { signIn, kept } = world(TOKENS);
  await signIn.start();
  assert.equal(await signIn.signIn("wrong"), false);
  assert.deepEqual(signIn.snapshot(), { status: "out", who: null, problem: "the bearer token is not recognised" });
  assert.equal(kept[TOKEN_KEY], undefined);
  assert.equal(await signIn.signIn("   "), false);
  assert.equal(signIn.snapshot().problem, "give a token");
});

test("a new tab: the token the browser keeps signs in with nothing asked", async () => {
  const { signIn, asked } = world(TOKENS, { [TOKEN_KEY]: "t-read" });
  await signIn.start();
  assert.deepEqual(signIn.snapshot(), { status: "in", who: { user: null, scopes: ["read"] }, problem: null });
  assert.deepEqual(asked, ["Bearer t-read"]);
  assert.equal(allowsText(signIn.snapshot().who), "read only");
});

test("signing out forgets the token", async () => {
  const { signIn, kept } = world(TOKENS, { [TOKEN_KEY]: "t-zach" });
  await signIn.start();
  signIn.signOut();
  assert.deepEqual(signIn.snapshot(), { status: "out", who: null, problem: null });
  assert.equal(kept[TOKEN_KEY], undefined);
  assert.equal(signIn.token(), "");
});

test("a kept token the server no longer accepts is forgotten, at the start or at a later call, and the screen says why", async () => {
  const gone = world(TOKENS, { [TOKEN_KEY]: "t-retired" });
  await gone.signIn.start();
  assert.deepEqual(gone.signIn.snapshot(), { status: "out", who: null, problem: "the bearer token is not recognised" });
  assert.equal(gone.kept[TOKEN_KEY], undefined);

  const later = world(TOKENS, { [TOKEN_KEY]: "t-zach" });
  await later.signIn.start();
  later.signIn.refused("the bearer token is not recognised");
  assert.deepEqual(later.signIn.snapshot(), { status: "out", who: null, problem: "the bearer token is not recognised" });
  assert.equal(later.kept[TOKEN_KEY], undefined);
});

test("a server nothing answers at, or one too old to say: signed out with why, and a kept token stays kept", async () => {
  const { signIn, kept, be } = world(TOKENS, { [TOKEN_KEY]: "t-zach" });
  be("down");
  await signIn.start();
  assert.equal(signIn.snapshot().status, "out");
  assert.match(signIn.snapshot().problem!, /^nothing answers at http:\/\/aip\.test \(connection refused\)$/);
  assert.equal(kept[TOKEN_KEY], "t-zach");
  be("old");
  await signIn.start();
  assert.match(signIn.snapshot().problem!, /needs aip server 0\.10\.0 or newer/);
  be("serve");
  await signIn.start();
  assert.equal(signIn.snapshot().status, "in");
});

test("what a token allows, in words", () => {
  assert.equal(allowsText(null), "");
  assert.equal(allowsText({ user: "x", scopes: null }), "");
  assert.equal(allowsText({ user: "x", scopes: ["read", "run"] }), "may read, run");
  assert.equal(allowsText({ user: "x", scopes: [] }), "may do nothing");
});

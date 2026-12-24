// The page's sign-in to a server with an identity provider (src/api/signin.ts), over a stand-in server and a
// stand-in source of passes: no browser, no launcher.
import assert from "node:assert/strict";
import { test } from "node:test";
import { SignIn, rolesText, type PassAnswer, type PassSource } from "../src/api/signin.ts";

const SERVER = "http://aip.test";

/** A server whose `/health` says `access` (or not), and whose `/whoami` knows the passes in `known`. */
function world(access: { issuer: string; client_id: string } | null, answers: PassAnswer[], known: Record<string, { user: string; roles: string[] }> = {}) {
  const asked: string[] = [];
  let down = false;
  const source: PassSource = {
    how: "run `aip login`",
    current: async () => { asked.push("pass"); return answers.length > 1 ? answers.shift()! : answers[0]; },
  };
  const fetcher = async (url: string, init?: { headers?: Record<string, string> }) => {
    asked.push(url.slice(SERVER.length));
    if (down) throw new Error("connection refused");
    const reply = (status: number, body: unknown) => ({ ok: status < 400, status, json: async () => body });
    if (url === `${SERVER}/health`) return reply(200, { aip: "0.10.0", ...(access ? { access } : {}) });
    const who = known[(init?.headers?.Authorization ?? "").replace("Bearer ", "")];
    return who ? reply(200, { user: who.user, user_id: `id-${who.user}`, roles: who.roles }) : reply(401, { error: { kind: "invalid_token" } });
  };
  return { signIn: new SignIn(SERVER, source, fetcher), asked, stop: () => { down = true; }, start: () => { down = false; } };
}

const ACCESS = { issuer: "http://id.test", client_id: "aip" };
const ZACH = { user: "zach", roles: ["aip:run:lending_*"] };

test("an open server or one with tokens: nothing is asked of the source, and nothing is held", async () => {
  const { signIn, asked } = world(null, [{ pass: "p1" }]);
  await signIn.start();
  assert.deepEqual(signIn.snapshot(), { access: null, pass: null, who: null, problem: null });
  assert.deepEqual(asked, ["/health"]);
  // Such a server's own 401 (a wrong token) is not sent again.
  assert.equal(await signIn.refused(), null);
  assert.ok(!asked.includes("pass"));
});

test("a server with an identity provider: the source's pass, and who the server says it is for", async () => {
  const { signIn, asked } = world(ACCESS, [{ pass: "p1" }], { p1: ZACH });
  let told = 0;
  signIn.subscribe(() => { told += 1; });
  await signIn.start();
  assert.deepEqual(signIn.snapshot(), { access: ACCESS, pass: "p1", who: { user: "zach", user_id: "id-zach", roles: ["aip:run:lending_*"] }, problem: null });
  assert.deepEqual(asked, ["/health", "pass", "/whoami"]);
  assert.ok(told > 0, "the header hears of it");
  assert.equal(rolesText(signIn.snapshot().who), "aip:run:lending_*");
});

test("nobody signed in: no pass, and the source's sentence; signing in later is picked up when asked again", async () => {
  const { signIn } = world(ACCESS, [{ pass: null, message: "not signed in: run `aip login`" }, { pass: "p1" }], { p1: { user: "nora", roles: [] } });
  await signIn.start();
  assert.deepEqual(signIn.snapshot(), { access: ACCESS, pass: null, who: null, problem: "not signed in: run `aip login`" });
  assert.equal(signIn.how, "run `aip login`");
  assert.equal(await signIn.renew(), "p1");
  assert.equal(signIn.snapshot().problem, null);
  assert.equal(rolesText(signIn.snapshot().who), "no AIP role: the built-in procedures only");
});

test("a call answered 401 asks the source again, and is sent once more with what it has now", async () => {
  const { signIn, asked } = world(ACCESS, [{ pass: "p1" }, { pass: "p2" }], { p1: ZACH, p2: ZACH });
  await signIn.start();
  asked.length = 0;
  // Calls refused together ask once.
  const [a, b] = await Promise.all([signIn.refused(), signIn.refused()]);
  assert.deepEqual([a, b], ["p2", "p2"]);
  assert.deepEqual(asked.filter((x) => x === "pass"), ["pass"]);
  assert.equal(signIn.snapshot().pass, "p2");
  // The same pass again asks the server nothing more about who it is for.
  asked.length = 0;
  assert.equal(await signIn.refused(), "p2");
  assert.deepEqual(asked, ["pass"]);
});

test("a sign-in that ended: the 401 leaves the page signed out, with why", async () => {
  const { signIn } = world(ACCESS, [{ pass: "p1" }, { pass: null, message: "signed out: run `aip login`" }], { p1: ZACH });
  await signIn.start();
  assert.equal(await signIn.refused(), null);
  assert.deepEqual(signIn.snapshot(), { access: ACCESS, pass: null, who: null, problem: "signed out: run `aip login`" });
});

test("a server nothing answered at the start is asked again at the first 401", async () => {
  const { signIn, stop, start } = world(ACCESS, [{ pass: "p1" }], { p1: ZACH });
  stop();
  await signIn.start();
  assert.equal(signIn.snapshot().access, null);
  start();
  assert.equal(await signIn.refused(), "p1");
  assert.deepEqual(signIn.snapshot().access, ACCESS);
});

test("a source that fails is why there is no pass", async () => {
  const signIn = new SignIn(SERVER, { how: "x", current: async () => { throw new Error("the console's process is gone"); } },
                            async () => ({ ok: true, status: 200, json: async () => ({ access: ACCESS }) }));
  await signIn.start();
  assert.equal(signIn.snapshot().problem, "the console's process is gone");
});

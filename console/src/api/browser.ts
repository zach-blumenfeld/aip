// A hosted page signs in at the identity provider itself (aip#55; aip docs/deploying.md, "A hosted, read-only
// console").
//
// A hosted page has no launcher and no `aip` beside it, so its `PassSource` (api/signin.ts) is the browser: the
// authorization-code flow with PKCE, as a public client (the `client_id` the server's `/health` names; no secret).
//
//   begin     the "Sign in" button. The page makes a verifier and a `state`, keeps both for the trip, and sends the
//             browser to the provider's `authorization_endpoint` with the verifier's SHA-256 (the challenge) and its
//             own address as `redirect_uri`.
//   complete  the provider sends the browser back to that address with `?code=&state=`. A `state` that is not the
//             one kept is not used. The code and the verifier are exchanged at the `token_endpoint` for a pass, a
//             token that renews it and an id token, and the address is put back to the page the person asked for.
//   current   the pass a call should carry: the one kept, renewed with the renewal token (`refresh_token`) when it
//             is about to run out or the server refused it.
//   signOut   forgets all three, and ends the provider's own session where it has an `end_session_endpoint`:
//             otherwise "Sign in" would sign the same person back in without asking, on a shared machine too.
//
// Everything is kept in `sessionStorage`: for this tab, until it is closed or the person signs out. A new tab
// signs in again, which the provider answers without asking for a password while its own session lasts.
//
// The endpoints come from the issuer's discovery document, fetched from the browser, as the exchange and the
// renewal are: the provider has to answer this page's origin (CORS), and the page has to be in a secure context
// (https, or localhost) for the browser to give it SHA-256 at all.
//
// No DOM: the tab's address and the two ways it changes are handed in (`Tab`), so `test/` runs this under node.

import type { Access, PassAnswer, PassSource } from "./signin.ts";
import type { Kept } from "./token.ts";

/** What the page asks the provider for: who the person is, and (`offline_access`) a token to renew the pass with.
 *  The same as the `aip` command's (`aip.client.login.SCOPE`). */
export const SCOPE = "openid profile email offline_access";

/** Where the tab keeps the sign-in (`sessionStorage`): the pass, the token that renews it and the id token. */
export const PASS_KEY = "aip.pass";
/** Where it keeps the sign-in under way across the trip to the provider: the `state`, the verifier, the page to return to. */
export const SIGNING_IN_KEY = "aip.signing-in";

/** A pass is renewed when this little of its life is left, or a quarter of it for a pass that lives under two minutes. */
const MARGIN_MS = 30_000;

/** The sign-in a tab keeps. Times are milliseconds since the epoch; `expires` null when the provider did not say. */
export interface KeptPass { server: string; issuer: string; pass: string; renewal: string | null; id: string | null; issued: number; expires: number | null }

interface SigningIn { server: string; state: string; verifier: string; back: string }

/** The tab: its address, and the two ways this changes it. */
export interface Tab {
  /** `location.href`. */
  address(): string;
  /** Go to another site (`location.assign`): the page ends here. */
  leave(url: string): void;
  /** Put the address right with no load (`history.replaceState`). */
  settle(url: string): void;
}

interface Reply { ok: boolean; status: number; json(): Promise<unknown> }
type Fetch = (input: string, init?: { method?: string; headers?: Record<string, string>; body?: string }) => Promise<Reply>;

/** The part of `crypto` this needs; `subtle` is absent outside a secure context. */
export interface Crypt {
  getRandomValues<T extends Uint8Array>(array: T): T;
  subtle?: { digest(algorithm: string, data: Uint8Array): Promise<ArrayBuffer> };
}

interface Discovery { authorization_endpoint?: string; token_endpoint?: string; end_session_endpoint?: string }

/** The address the provider sends the browser back to, exactly as the page sends it and as it has to be registered
 *  there: the page's own, with no query and no `#...`, and no `index.html` at its end. */
export function redirectAddress(href: string): string {
  const url = new URL(href);
  return url.origin + url.pathname.replace(/\/index\.html$/, "/");
}

function base64url(bytes: Uint8Array): string {
  let text = "";
  for (const byte of bytes) text += String.fromCharCode(byte);
  return btoa(text).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** The PKCE challenge of a verifier (S256): the base64url of its SHA-256. */
export async function challengeOf(verifier: string, crypt: Crypt): Promise<string> {
  if (!crypt.subtle) throw new Error(NEEDS_HTTPS);
  return base64url(new Uint8Array(await crypt.subtle.digest("SHA-256", new TextEncoder().encode(verifier))));
}

export const NEEDS_HTTPS = "signing in needs this page to be served over https (or from localhost): a browser gives a page on plain http nothing to sign in with";

/** When a pass says it runs out (`exp`), in milliseconds, or null when it does not read as one. */
function expiryOf(pass: string): number | null {
  try {
    const body = JSON.parse(atob(pass.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))) as { exp?: unknown };
    return typeof body.exp === "number" ? body.exp * 1000 : null;
  } catch { return null; }
}

/** The provider's words for a refusal: `error_description`, else `error`. */
function said(body: unknown, otherwise: string): string {
  const reply = (body ?? {}) as { error?: unknown; error_description?: unknown };
  return typeof reply.error_description === "string" && reply.error_description ? reply.error_description
    : typeof reply.error === "string" && reply.error ? reply.error : otherwise;
}

export interface BrowserSignInOptions {
  server: string;
  /** The server's `access` (its `/health`), once known: the issuer and the application to sign in as. */
  access: () => Access | null;
  /** `sessionStorage`. */
  kept: Kept;
  tab: Tab;
  fetch?: Fetch;
  crypt?: Crypt;
  now?: () => number;
}

export class BrowserSignIn implements PassSource {
  how = "press Sign in on this page, which takes you to the identity provider and back";
  /** Why the last sign-in that came back gave no pass. */
  private problem: string | null = null;
  private found: Promise<Discovery> | null = null;
  private server: string;
  private access: () => Access | null;
  private kept: Kept;
  private tab: Tab;
  private fetch: Fetch;
  private crypt: Crypt;
  private now: () => number;

  constructor(options: BrowserSignInOptions) {
    this.server = options.server;
    this.access = options.access;
    this.kept = options.kept;
    this.tab = options.tab;
    this.fetch = options.fetch ?? ((input, init) => fetch(input, init));
    this.crypt = options.crypt ?? (globalThis.crypto as unknown as Crypt);
    this.now = options.now ?? (() => Date.now());
  }

  /** The address to register at the identity provider as a redirect address (and a post-logout one). */
  redirectAddress(): string { return redirectAddress(this.tab.address()); }

  // ------------------------------------------------------------------ what the tab keeps

  private read<T>(key: string): T | null {
    try {
      const value = JSON.parse(this.kept.getItem(key) ?? "null") as (T & { server?: string }) | null;
      return value !== null && typeof value === "object" && value.server === this.server ? value : null;
    } catch { return null; }
  }

  /** The sign-in this tab keeps for this server, or none. */
  keptPass(): KeptPass | null { return this.read<KeptPass>(PASS_KEY); }

  private keep(issued: { access_token?: unknown; refresh_token?: unknown; id_token?: unknown; expires_in?: unknown }, before: KeptPass | null): KeptPass | null {
    if (typeof issued.access_token !== "string" || !issued.access_token) return null;
    const now = this.now();
    const pass: KeptPass = {
      server: this.server, issuer: this.access()?.issuer ?? before?.issuer ?? "", pass: issued.access_token,
      // A provider that does not hand out a new renewal token with each pass means the old one still holds.
      renewal: typeof issued.refresh_token === "string" && issued.refresh_token ? issued.refresh_token : before?.renewal ?? null,
      id: typeof issued.id_token === "string" && issued.id_token ? issued.id_token : before?.id ?? null,
      issued: now,
      expires: typeof issued.expires_in === "number" ? now + issued.expires_in * 1000 : expiryOf(issued.access_token),
    };
    this.kept.setItem(PASS_KEY, JSON.stringify(pass));
    return pass;
  }

  private forget(): void {
    this.kept.removeItem(PASS_KEY);
  }

  /** The pass is about to run out (or has): under 30 seconds of it are left, or under a quarter of a short one's life. */
  private due(pass: KeptPass): boolean {
    if (pass.expires === null) return false;
    return this.now() >= pass.expires - Math.min(MARGIN_MS, (pass.expires - pass.issued) / 4);
  }

  /** The kept pass should be renewed before the next call (and there is a token to renew it with). */
  stale(): boolean {
    const pass = this.keptPass();
    return pass !== null && pass.renewal !== null && this.due(pass);
  }

  // ------------------------------------------------------------------ the provider

  private discover(): Promise<Discovery> {
    const issuer = this.access()?.issuer ?? this.keptPass()?.issuer;
    if (!issuer) return Promise.reject(new Error("the server names no identity provider"));
    const at = `${issuer.replace(/\/+$/, "")}/.well-known/openid-configuration`;
    this.found ??= (async () => {
      let res: Reply;
      try { res = await this.fetch(at, { headers: { Accept: "application/json" } }); }
      catch (e) { throw new Error(`the identity provider did not answer at ${at} (${e instanceof Error ? e.message : String(e)}); it has to allow this page's origin (CORS)`); }
      if (!res.ok) throw new Error(`the identity provider answered ${res.status} at ${at}`);
      return (await res.json()) as Discovery;
    })();
    // A provider that did not answer is asked again next time.
    this.found.catch(() => { this.found = null; });
    return this.found;
  }

  private async token(form: Record<string, string>): Promise<{ issued: Record<string, unknown> } | { refused: string } | { down: string }> {
    let res: Reply;
    try {
      const found = await this.discover();
      if (!found.token_endpoint) return { down: "the identity provider's discovery document names no token_endpoint" };
      res = await this.fetch(found.token_endpoint, {
        method: "POST", headers: { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams(form).toString(),
      });
    } catch (e) { return { down: e instanceof Error ? e.message : String(e) }; }
    let body: unknown = null;
    try { body = await res.json(); } catch { /* not JSON */ }
    if (res.ok && body !== null && typeof body === "object") return { issued: body as Record<string, unknown> };
    return res.status >= 500 ? { down: `the identity provider answered ${res.status}` } : { refused: said(body, `the identity provider answered ${res.status}`) };
  }

  // ------------------------------------------------------------------ signing in

  /** Start a sign-in: send the browser to the provider, to come back to this page (`back` is its `#...`, the page
   *  the person asked for). Throws, with a sentence, when the browser cannot be sent. */
  async begin(): Promise<void> {
    const access = this.access();
    if (access === null) throw new Error("the server names no identity provider");
    const found = await this.discover();
    if (!found.authorization_endpoint) throw new Error("the identity provider's discovery document names no authorization_endpoint");
    const verifier = base64url(this.crypt.getRandomValues(new Uint8Array(32)));
    const state = base64url(this.crypt.getRandomValues(new Uint8Array(16)));
    const challenge = await challengeOf(verifier, this.crypt);
    const here = new URL(this.tab.address());
    const signingIn: SigningIn = { server: this.server, state, verifier, back: here.hash };
    this.kept.setItem(SIGNING_IN_KEY, JSON.stringify(signingIn));
    this.problem = null;
    const to = new URL(found.authorization_endpoint);
    for (const [name, value] of Object.entries({
      response_type: "code", client_id: access.client_id, redirect_uri: this.redirectAddress(), scope: SCOPE, state,
      code_challenge: challenge, code_challenge_method: "S256",
    })) to.searchParams.set(name, value);
    this.tab.leave(to.toString());
  }

  /** The provider sent the browser back (`?code=&state=`, or `?error=`): take the pass the code stands for, or say
   *  why there is none, and put the address back to the page the person asked for. */
  private async complete(): Promise<void> {
    const here = new URL(this.tab.address());
    const answer = here.searchParams;
    if (!answer.has("code") && !answer.has("error")) return;
    const started = this.read<SigningIn>(SIGNING_IN_KEY);
    this.kept.removeItem(SIGNING_IN_KEY);
    this.tab.settle(here.origin + here.pathname + (started?.back || here.hash));
    if (started === null || !answer.get("state") || answer.get("state") !== started.state) {
      this.problem = "the sign-in that came back is not the one this page started (its `state` does not match), so it was not used: sign in again";
      return;
    }
    const error = answer.get("error");
    if (error !== null) {
      const why = answer.get("error_description");
      this.problem = error === "access_denied" ? `the identity provider refused the sign-in${why ? `: ${why}` : ""}`
        : `the identity provider did not sign you in: ${why || error}`;
      return;
    }
    const asked = await this.token({
      grant_type: "authorization_code", code: answer.get("code") ?? "", redirect_uri: redirectAddress(here.href),
      client_id: this.access()?.client_id ?? "", code_verifier: started.verifier,
    });
    if ("issued" in asked && this.keep(asked.issued, null) !== null) {
      this.problem = null;
      return;
    }
    this.problem = `the identity provider signed you in and then gave this page no pass: ${"issued" in asked ? "its answer holds no access_token" : "refused" in asked ? asked.refused : asked.down}`;
  }

  /** The pass a call should carry now. `refused`: the server answered 401 to the one kept, so it is renewed
   *  whatever its expiry says. */
  async current(refused = false): Promise<PassAnswer> {
    await this.complete();
    const pass = this.keptPass();
    if (pass === null) return { pass: null, message: this.problem ?? "" };
    if (!refused && !this.due(pass)) return { pass: pass.pass };
    const over = refused || (pass.expires !== null && this.now() >= pass.expires);
    if (pass.renewal === null) {
      if (!over) return { pass: pass.pass };
      this.forget();
      return { pass: null, message: "signed out: the pass ran out and the identity provider gave no token to renew it with. Sign in again" };
    }
    const asked = await this.token({ grant_type: "refresh_token", refresh_token: pass.renewal, client_id: this.access()?.client_id ?? "", scope: SCOPE });
    if ("issued" in asked) {
      const renewed = this.keep(asked.issued, pass);
      if (renewed !== null) return { pass: renewed.pass };
    }
    if ("down" in asked) {
      // A provider that does not answer signs nobody out: the pass is used while it lasts, and asked for again after.
      return over ? { pass: null, message: `the pass ran out and could not be renewed: ${asked.down}` } : { pass: pass.pass };
    }
    this.forget();
    return { pass: null, message: `signed out: the identity provider no longer renews this sign-in (${"refused" in asked ? asked.refused : "its answer holds no access_token"}). Sign in again` };
  }

  /** Forget the sign-in, and end the provider's own session when it says where (`end_session_endpoint`): the
   *  browser goes there and is sent back to this page. True when the browser left. */
  async signOut(): Promise<boolean> {
    const pass = this.keptPass();
    this.forget();
    this.kept.removeItem(SIGNING_IN_KEY);
    this.problem = null;
    let found: Discovery;
    try { found = await this.discover(); } catch { return false; }
    if (!found.end_session_endpoint) return false;
    const to = new URL(found.end_session_endpoint);
    const client = this.access()?.client_id;
    if (client) to.searchParams.set("client_id", client);
    if (pass?.id) to.searchParams.set("id_token_hint", pass.id);
    to.searchParams.set("post_logout_redirect_uri", this.redirectAddress());
    this.tab.leave(to.toString());
    return true;
  }
}

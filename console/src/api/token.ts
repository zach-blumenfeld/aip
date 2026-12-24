// Signing in to a server with tokens from a hosted page (aip#35; aip docs/deploying.md, "A hosted, read-only
// console").
//
// A hosted page has no launcher and no `aip` beside it: the person gives it a bearer token on the sign-in screen
// (views/SignIn.tsx), the server says whose it is and what it allows (`GET /whoami`: the token's name and its
// scopes), and the browser keeps it until the person signs out, so a new tab does not ask again. The server
// decides everything: a token it does not know is refused in its own words, and an open server, which answers
// `/whoami` with no token at all, has nothing to sign in to.
//
// The console on one's own machine does none of this: its token is typed on the Server page and kept for the
// tab's session (api/client.ts). A server with an identity provider takes no token; that is api/signin.ts.

/** Where the browser keeps the token: `localStorage` on a hosted page. */
export const TOKEN_KEY = "aip.token";

/** `GET /whoami` on an open server or one with tokens: the token's name, and what it allows. */
export interface TokenWho { user: string | null; scopes: string[] | null }

export interface TokenState {
  /** `unknown` until the server was asked; `open`: the server wants no token; `in`: it accepted the one kept;
   *  `out`: it wants one and has none it accepts. */
  status: "unknown" | "open" | "in" | "out";
  who: TokenWho | null;
  /** Why the person is signed out, when there is something to say: the server's sentence for a token it refused. */
  problem: string | null;
}

/** The part of `Storage` this needs. */
export interface Kept { getItem(key: string): string | null; setItem(key: string, value: string): void; removeItem(key: string): void }

type Fetch = (input: string, init?: { headers?: Record<string, string> }) => Promise<{ ok: boolean; status: number; json(): Promise<unknown> }>;

type Asked = { ok: true; who: TokenWho } | { ok: false; refused: boolean; message: string };

export class TokenSignIn {
  private state: TokenState = { status: "unknown", who: null, problem: null };
  private listeners = new Set<() => void>();
  private server: string;
  private kept: Kept;
  private fetch: Fetch;

  constructor(server: string, kept: Kept, fetcher: Fetch = (input, init) => fetch(input, init)) {
    this.server = server;
    this.kept = kept;
    this.fetch = fetcher;
  }

  snapshot = (): TokenState => this.state;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };

  private set(state: TokenState): void {
    this.state = state;
    for (const listener of this.listeners) listener();
  }

  /** The token the page's calls carry: the one the browser keeps, or none. */
  token(): string { return this.kept.getItem(TOKEN_KEY) ?? ""; }

  private async ask(token: string): Promise<Asked> {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (token) headers.Authorization = `Bearer ${token}`;
    let res: Awaited<ReturnType<Fetch>>;
    try { res = await this.fetch(`${this.server}/whoami`, { headers }); }
    catch (e) { return { ok: false, refused: false, message: `nothing answers at ${this.server} (${e instanceof Error ? e.message : String(e)})` }; }
    let body: unknown = null;
    try { body = await res.json(); } catch { /* not JSON */ }
    if (res.ok) {
      const who = (body ?? {}) as Partial<TokenWho>;
      return { ok: true, who: { user: typeof who.user === "string" ? who.user : null, scopes: Array.isArray(who.scopes) ? who.scopes.map(String) : null } };
    }
    const said = (body as { error?: { message?: string } } | null)?.error?.message;
    if (res.status === 401) return { ok: false, refused: true, message: said ?? "the server refused the token" };
    if (res.status === 404) return { ok: false, refused: false, message: `${this.server} does not say who a token is for (no /whoami): this console needs aip server 0.10.0 or newer` };
    return { ok: false, refused: false, message: said ?? `${this.server} answered ${res.status}` };
  }

  /** Ask the server about the token the browser keeps (at the page's start, and when another tab signed in or
   *  out). With none kept, an open server answers and there is nothing to sign in to; a server with tokens
   *  refuses, and the person is asked for one with nothing said. A kept token the server no longer accepts is
   *  forgotten, and the screen says why. */
  async start(): Promise<void> {
    const token = this.token();
    const asked = await this.ask(token);
    if (asked.ok) return this.set({ status: token ? "in" : "open", who: asked.who, problem: null });
    if (asked.refused && token) this.kept.removeItem(TOKEN_KEY);
    this.set({ status: "out", who: null, problem: token || !asked.refused ? asked.message : null });
  }

  /** Sign in with `token`: kept only once the server accepts it. False, with why in `problem`, when it does not. */
  async signIn(token: string): Promise<boolean> {
    const given = token.trim();
    if (!given) {
      this.set({ status: "out", who: null, problem: "give a token" });
      return false;
    }
    const asked = await this.ask(given);
    if (!asked.ok) {
      this.set({ status: "out", who: null, problem: asked.message });
      return false;
    }
    this.kept.setItem(TOKEN_KEY, given);
    this.set({ status: "in", who: asked.who, problem: null });
    return true;
  }

  /** Forget the token. */
  signOut(): void {
    this.kept.removeItem(TOKEN_KEY);
    this.set({ status: "out", who: null, problem: null });
  }

  /** A call answered 401 with the token the browser keeps: the server stopped accepting it. */
  refused(message: string): void {
    if (this.state.status !== "in") return;
    this.kept.removeItem(TOKEN_KEY);
    this.set({ status: "out", who: null, problem: message });
  }
}

/** What a token allows, in the header's words, from its scopes (`read`, `run`, `publish`). */
export function allowsText(who: TokenWho | null): string {
  if (who === null || who.scopes === null) return "";
  const has = (scope: string) => who.scopes!.includes(scope);
  if (has("read") && has("run") && has("publish")) return "may read, record runs and publish";
  if (who.scopes.length === 1 && has("read")) return "read only";
  return who.scopes.length === 0 ? "may do nothing" : `may ${who.scopes.join(", ")}`;
}

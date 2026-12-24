// Signing in to a server that uses an identity provider (aip#55; aip docs/server-design.md, Auth).
//
// Such a server says so in `GET /health` (`access`: the issuer and the application to sign in as) and wants a
// pass, a short-lived token the provider signed, on every other call. The page never signs anyone in itself: it
// asks a `PassSource` for the current pass, at start and again whenever a call answers 401, since a pass runs
// out. The console on one's own machine has one source, the launcher (`GET /console/pass`, which asks `aip login
// --pass`: the sign-in `aip login` keeps, renewed by the CLI). A hosted page has no launcher behind it (aip#35):
// its source is `hostedPass` in api/client.ts, which has no pass to give until a browser sign-in is built behind
// the same two methods.
//
// Who is signed in and with which AIP roles is asked of the server (`GET /whoami`), not read out of the pass:
// which field of the pass holds the roles, and what each is mapped to, is the server's configuration.
//
// On an open server or one with tokens none of this happens: `access` stays null and nothing is asked.

/** `access` of the server's `GET /health`: the identity provider's address, and the application to sign in as. */
export interface Access { issuer: string; client_id: string }

/** The current pass, or none and why in the source's words ("not signed in: run `aip login`"). */
export interface PassAnswer { pass: string | null; message?: string }

/** Where the page gets its pass. */
export interface PassSource {
  /** The pass a call should carry now, renewed if it was about to run out. Asked at start and after every 401. */
  current(): Promise<PassAnswer>;
  /** What to tell someone when there is no pass: how to sign in with this source. */
  how: string;
}

/** `GET /whoami`: who the server takes the caller for, with their AIP roles as the server reads them. */
export interface Who { user: string | null; user_id: string | null; roles: string[] | null }

export interface SignInState {
  /** Null until the server is known to use an identity provider; null for good on any other server. */
  access: Access | null;
  /** The pass calls carry; null when nobody is signed in (or none was asked for yet). */
  pass: string | null;
  who: Who | null;
  /** Why there is no pass, when the server wants one. */
  problem: string | null;
}

type Fetch = (input: string, init?: { headers?: Record<string, string> }) => Promise<{ ok: boolean; status: number; json(): Promise<unknown> }>;

export class SignIn {
  private state: SignInState = { access: null, pass: null, who: null, problem: null };
  private listeners = new Set<() => void>();
  private renewing: Promise<string | null> | null = null;
  private server: string;
  private source: PassSource;
  private fetch: Fetch;

  constructor(server: string, source: PassSource, fetcher: Fetch = (input, init) => fetch(input, init)) {
    this.server = server;
    this.source = source;
    this.fetch = fetcher;
  }

  snapshot = (): SignInState => this.state;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };

  private set(change: Partial<SignInState>): void {
    this.state = { ...this.state, ...change };
    for (const listener of this.listeners) listener();
  }

  /** How to sign in with this page's source. */
  get how(): string { return this.source.how; }

  /** Ask the server whether it uses an identity provider and, when it does, the source for a pass. A server
   *  nothing answers at is left as not known: a later 401 asks again (`refused`). */
  async start(): Promise<void> {
    if (this.state.access === null) {
      let access: Access | null = null;
      try {
        const res = await this.fetch(`${this.server}/health`, { headers: { Accept: "application/json" } });
        const health = res.ok ? ((await res.json()) as { access?: Access }) : {};
        if (health.access && typeof health.access.issuer === "string") access = health.access;
      } catch { /* nothing answers: not known */ }
      if (access === null) return;
      this.set({ access });
    }
    await this.renew();
  }

  /** Ask the source for the current pass, and the server who it is for. One question at a time: calls that were
   *  refused together wait for the same answer. */
  renew(): Promise<string | null> {
    this.renewing ??= this.ask().finally(() => { this.renewing = null; });
    return this.renewing;
  }

  private async ask(): Promise<string | null> {
    let answer: PassAnswer;
    try { answer = await this.source.current(); } catch (e) { answer = { pass: null, message: e instanceof Error ? e.message : String(e) }; }
    if (!answer.pass) {
      this.set({ pass: null, who: null, problem: answer.message || "not signed in" });
      return null;
    }
    const changed = answer.pass !== this.state.pass;
    this.set({ pass: answer.pass, problem: null });
    if (changed || this.state.who === null) this.set({ who: await this.whoami(answer.pass) });
    return answer.pass;
  }

  private async whoami(pass: string): Promise<Who | null> {
    try {
      const res = await this.fetch(`${this.server}/whoami`, { headers: { Accept: "application/json", Authorization: `Bearer ${pass}` } });
      return res.ok ? ((await res.json()) as Who) : null;
    } catch { return null; }
  }

  /** A call answered 401: the pass to send it once more with, as the source has it now, or null when there is
   *  none to send (no identity provider, or nobody signed in). */
  async refused(): Promise<string | null> {
    if (this.state.access === null) {
      await this.start();
      return this.state.pass;
    }
    return this.renew();
  }
}

/** What the header says of a signed-in caller's roles: the AIP roles, or that there are none. */
export function rolesText(who: Who | null): string {
  if (who === null || who.roles === null) return "";
  return who.roles.length === 0 ? "no AIP role: the built-in procedures only" : who.roles.join(", ");
}

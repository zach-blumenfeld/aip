import { consoleConfig, isHosted, launcherPass, wakeServer } from "./console";
import { BrowserSignIn } from "./browser.ts";
import { SignIn } from "./signin.ts";
import { TOKEN_KEY, TokenSignIn } from "./token.ts";
import type {
  ApiErrorBody, AuditRow, BundleFile, BundleGraph, BundleRow, CatalogEntry, Description, Health, NamedQuery, RunRecord, RunSummary, SearchHit,
} from "./types";

/** The server the console was started for (`aip-console --server URL`, else `aip config`); the page calls it
 *  directly, and the runs the console starts are recorded on the same one. Empty in folder mode, where nothing calls it. */
export function serverUrl(): string {
  return consoleConfig().server ?? "";
}

/** The bearer token. The console on one's own machine keeps it in sessionStorage, never beyond the tab's session
 *  (the Server page sets it); a hosted page keeps the one the person signed in with until they sign out
 *  (`tokenSignIn`, api/token.ts). */
export function token(): string {
  return isHosted() ? tokenSignIn().token() : sessionStorage.getItem(TOKEN_KEY) ?? "";
}

/** The Server page's token box, on one's own machine. */
export function setToken(token: string | null): void {
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

let tokens: TokenSignIn | null = null;

/** A hosted page's sign-in to a server with tokens (api/token.ts): the token the browser keeps until sign-out,
 *  whose it is and what it allows. Nothing asks it on one's own machine. */
export function tokenSignIn(): TokenSignIn {
  tokens ??= new TokenSignIn(serverUrl(), localStorage);
  return tokens;
}

let browser: BrowserSignIn | null = null;

/** Where a hosted page gets its pass for a server with an identity provider (api/browser.ts): it has no launcher
 *  to ask, so it signs the person in at the provider itself and keeps the pass for this tab's session. The sign-in
 *  screen's button starts it (`begin`). Nothing asks it on one's own machine. */
export function browserSignIn(): BrowserSignIn {
  browser ??= new BrowserSignIn({
    server: serverUrl(), access: () => signIn().snapshot().access, kept: sessionStorage,
    tab: {
      address: () => window.location.href,
      leave: (url) => window.location.assign(url),
      settle: (url) => window.history.replaceState(null, "", url),
    },
  });
  return browser;
}

let signedIn: SignIn | null = null;

/** The page's sign-in to a server with an identity provider (api/signin.ts): the pass its calls carry, asked of
 *  the launcher, or on a hosted page of the browser's own sign-in. On an open server or one with tokens it holds
 *  nothing and the token above is what is sent. */
export function signIn(): SignIn {
  signedIn ??= new SignIn(serverUrl(), isHosted() ? browserSignIn() : launcherPass);
  return signedIn;
}

export class ApiError extends Error {
  status: number;
  kind: string;
  location?: string;

  constructor(status: number, kind: string, message: string, location?: string) {
    super(message);
    this.status = status;
    this.kind = kind;
    this.location = location;
  }
}

/** `kind: message` for an API error, the text of anything else. */
export function describe(e: unknown): string {
  return e instanceof ApiError ? `${e.kind}: ${e.message}` : e instanceof Error ? e.message : String(e);
}

/** Fetch with the pass of the page's sign-in, else the bearer token; a non-2xx response becomes an ApiError from
 *  the envelope (a hosted page sends the token the person signed in with). A local server stops when idle (aip docs/server-design.md, The local server), so a request
 *  nothing answers asks the console's process to wake it and is sent once more. A call answered 401 asks the
 *  sign-in for the current pass (a pass runs out, and `aip login` may have been run since) and is sent once more
 *  with it. A hosted page's pass that is about to run out is renewed before the call. */
async function send(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body) headers.set("Content-Type", "application/json");
  if (signIn().stale()) await signIn().renew();
  const pass = signIn().snapshot().pass;
  const bearer = pass ?? token();
  if (bearer) headers.set("Authorization", `Bearer ${bearer}`);
  let res: Response;
  try {
    res = await fetch(serverUrl() + path, { ...init, headers });
  } catch (e) {
    if (!(await wakeServer())) throw new ApiError(0, "unreachable", `nothing answers at ${serverUrl()} (${e instanceof Error ? e.message : String(e)})`);
    res = await fetch(serverUrl() + path, { ...init, headers });
  }
  if (res.status === 401) {
    const renewed = await signIn().refused();
    if (renewed !== null) {
      headers.set("Authorization", `Bearer ${renewed}`);
      res = await fetch(serverUrl() + path, { ...init, headers });
    }
  }
  if (!res.ok) {
    let body: ApiErrorBody | null = null;
    try { body = (await res.json()) as ApiErrorBody; } catch { /* not an envelope */ }
    const error = body?.error;
    // A hosted page's token the server stopped accepting: signed out, and the sign-in screen says why.
    if (res.status === 401 && isHosted() && signIn().snapshot().access === null) tokenSignIn().refused(error?.message ?? "the server refused the token");
    throw new ApiError(res.status, error?.kind ?? "http_error", error?.message ?? res.statusText, error?.location);
  }
  return res;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  return (await (await send(path, init)).json()) as T;
}

function query(params: Record<string, string | number | boolean | null | undefined>): string {
  const q = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") q.set(key, String(value));
  }
  const text = q.toString();
  return text ? `?${text}` : "";
}

/** Which runs: every field optional. `draft` true is the runs of bundles with no revision, false of published ones. */
export interface RunFilter {
  name?: string;
  status?: string;
  agent?: string;
  session?: string;
  user?: string;
  draft?: boolean;
  limit?: number;
}

/** The header in which a server with an identity provider lists the procedures an audit answer covers, when the
 *  caller's roles left out some of what was asked (aip docs/server-design.md, Audit, "Whom an answer is about"). */
export const COVERED = "X-AIP-Covered";

/** An audit query's rows, and the names of the procedures they cover when the server says so (null: everything asked). */
export interface AuditAnswer {
  rows: AuditRow[];
  covered: string[] | null;
}

export function coveredOf(header: string | null): string[] | null {
  return header === null ? null : header.split(",").map((name) => name.trim()).filter((name) => name !== "");
}

/** An audit query's parameters (aip docs/server-design.md, Audit). */
export interface AuditFilter extends RunFilter {
  window?: number;
  repeats?: number;
  key?: string;
}

const enc = encodeURIComponent;

export const api = {
  /** What the server is; sent with the page's token or pass, since it says where its store is to a caller who may read. */
  health: () => request<Health>("/health"),
  catalog: () => request<CatalogEntry[]>("/catalog"),
  search: (q: string, limit = 20) => request<SearchHit[]>(`/catalog/search${query({ q, limit })}`),
  /** `ref` is a name, `name@rev`, or `name@latest`. */
  info: (ref: string) => request<Description>(`/catalog/${enc(ref)}`),
  /** The revision's graph, with the source and the files' text. */
  graph: (ref: string) => request<BundleGraph>(`/catalog/${enc(ref)}/graph`),
  /** Every bundle the store holds; `drafts` true for the ones with no revision. */
  bundles: (drafts?: boolean) => request<BundleRow[]>(`/bundles${query({ drafts })}`),
  bundle: (bundleId: string) => request<Description>(`/bundles/${enc(bundleId)}`),
  bundleGraph: (bundleId: string) => request<BundleGraph>(`/bundles/${enc(bundleId)}/graph`),

  // Runs are driven by the `aip` CLI the console spawns (api/console.ts); the page only reads them.
  runs: (filter: RunFilter = {}) => request<RunSummary[]>(`/runs${query({ ...filter })}`),
  run: (id: string) => request<RunRecord>(`/runs/${enc(id)}`),

  /** Pin `revision` as what the bare name resolves to; null clears the pin. Needs the publish scope. */
  pin: (name: string, revision: string | null) =>
    request<{ name: string; pinned: string | null }>(`/catalog/${enc(name)}/pin`, { method: "POST", body: JSON.stringify({ revision }) }),
  retire: (name: string, revision: string) =>
    request<{ name: string; revision: string; retired: boolean }>(`/catalog/${enc(name)}/retire`, { method: "POST", body: JSON.stringify({ revision }) }),

  audit: () => request<NamedQuery[]>("/audit"),
  auditQuery: async (name: string, filter: AuditFilter = {}): Promise<AuditAnswer> => {
    const res = await send(`/audit/${enc(name)}${query({ ...filter })}`);
    return { rows: (await res.json()) as AuditRow[], covered: coveredOf(res.headers.get(COVERED)) };
  },
};

/** The text of `procedure.aip`, off the graph's `Procedure` node. */
export function sourceOf(bundle: BundleGraph): string {
  const procedure = bundle.graph.nodes.find((n) => n.labels.includes("Procedure"));
  const source = procedure?.properties.source;
  return typeof source === "string" ? source : "";
}

/** Everything the bundle was compiled from: `procedure.aip` first (it has no hash of its own in the graph), then its files. */
export function allFiles(bundle: BundleGraph): BundleFile[] {
  const source = sourceOf(bundle);
  return [{ path: "procedure.aip", size: new TextEncoder().encode(source).length, sha256: "", mode: 0o644, text: source, base64: null },
          ...filesOf(bundle)];
}

/** The graph of a reference: a revision's, or for `bundle:<id>` the bundle's by id. */
export function graphOf(ref: string): Promise<BundleGraph> {
  return ref.startsWith("bundle:") ? api.bundleGraph(ref.slice(7)) : api.graph(ref);
}

/** The bundle's files, off the graph's `File` nodes, by path. */
export function filesOf(bundle: BundleGraph): BundleFile[] {
  const text = (v: unknown) => (typeof v === "string" ? v : null);
  return bundle.graph.nodes.filter((n) => n.labels.includes("File")).map((n) => ({
    path: String(n.properties.path ?? ""), size: Number(n.properties.size ?? 0), sha256: String(n.properties.sha256 ?? ""),
    mode: Number(n.properties.mode ?? 0o644), text: text(n.properties.text), base64: text(n.properties.base64),
  })).sort((a, b) => a.path.localeCompare(b.path));
}

import { useEffect, useState, useSyncExternalStore } from "react";
import { api, describe, serverUrl, setToken, signIn, token, tokenSignIn } from "../api/client";
import { HOSTED_CONFIG, NEEDS_LAUNCHER, consoleConfig } from "../api/console";
import { STORE_UNSAID, storeText } from "../api/store.ts";
import { allowsText } from "../api/token.ts";
import type { Health } from "../api/types";
import { inCode } from "./SignIn";

/** The server this console was started for, and the bearer token this browser sends it (never beyond the
 *  session, so it lives in sessionStorage). The server itself is fixed by `aip-console --server URL` (or
 *  `aip config`), since the runs the console starts are recorded on it too. A server with an identity provider
 *  takes no token: the page shows who is signed in with the `aip` command, and their AIP roles.
 *
 *  Under the server is its store, where it keeps the catalog and the runs: the Relate file or the Neo4j address its
 *  `GET /health` names to a caller who may read there, asked again when the token or the sign-in changes.
 *
 *  On a hosted page (aip#35) the server is the one its `console.json` names, nothing runs, and the token is the one
 *  the person signed in with on the sign-in screen: whose it is, what it allows, and the way out. On a server with
 *  an identity provider the page signed the person in at the provider itself, and has the way out too. */
export function Server() {
  const signedIn = useSyncExternalStore(signIn().subscribe, signIn().snapshot);
  const withToken = useSyncExternalStore(tokenSignIn().subscribe, tokenSignIn().snapshot);
  const [bearer, setBearer] = useState(token());
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const config = consoleConfig();
  // undefined: asking; a string: why the server gave no answer
  const [health, setHealth] = useState<Health | string | undefined>(undefined);
  const [asked, setAsked] = useState(0);

  useEffect(() => {
    let current = true;
    api.health().then((h) => { if (current) setHealth(h); }, (e) => { if (current) setHealth(describe(e)); });
    return () => { current = false; };
  }, [asked, signedIn.pass, withToken.status]);

  const save = async () => {
    setError(null);
    setNote(null);
    setToken(bearer || null);
    setAsked((n) => n + 1);
    try {
      const all = await api.catalog();
      setNote(`Saved. The catalog at ${serverUrl()} has ${all.length} ${all.length === 1 ? "procedure" : "procedures"}.`);
    } catch (e) {
      setError(describe(e));
    }
  };

  return (
    <article className="server">
      <h1>Server</h1>
      <dl>
        <dt>server</dt>
        <dd>
          <code data-testid="server-url">{config.server}</code>{" "}
          <span className="muted small">
            {config.hosted
              ? <>from this page's <code>{HOSTED_CONFIG}</code>; the page calls it directly</>
              : config.local
              ? <>the local server: <code>aip</code> starts it on this machine when a command needs it, and it stops when idle</>
              : <>from <code>aip-console --server</code>, else <code>aip config</code>; the page calls it directly</>}
          </span>
        </dd>
        <dt>store</dt>
        <dd data-testid="server-store">
          {health === undefined ? <span className="muted">asking the server</span>
            : typeof health === "string" ? <span className="muted">unknown: {health}</span>
            : storeText(health) === null ? <span className="muted">unknown: {STORE_UNSAID}</span>
            : <><code>{storeText(health)}</code>{" "}
                <span className="muted small">where the server keeps its catalog and its runs, as it says</span></>}
        </dd>
        {config.hosted
          ? <><dt>runs</dt><dd data-testid="server-read-only">none from this page, which reads: {inCode(NEEDS_LAUNCHER)}{" "}
                (<code>npx aip-console --server {serverUrl()}</code>)</dd></>
          : <><dt>runs</dt><dd>by <code>aip {config.aip?.version}</code> (language {config.aip?.language}) on this machine, in <code>{config.workdir}</code></dd></>}
        {config.hosted && signedIn.access === null && (
          <>
            <dt>signed in</dt>
            <dd data-testid="server-signed-in">
              {withToken.status === "open" ? <span className="muted">nobody: this server is open and asks for no token</span>
                : <>with {withToken.who?.user ? <>the token of <code>{withToken.who.user}</code></> : "a token with no name"}
                    {allowsText(withToken.who) && <>, which <span data-testid="server-allows">{allowsText(withToken.who)}</span></>}{" "}
                    <span className="muted small">this browser keeps it until you sign out</span>{" "}
                    <button type="button" onClick={() => tokenSignIn().signOut()}>Sign out</button></>}
            </dd>
          </>
        )}
        {signedIn.access !== null && (
          <>
            <dt>identity provider</dt>
            <dd><code data-testid="issuer">{signedIn.access.issuer}</code>{" "}
              {config.hosted
                ? <span className="muted small" data-testid="issuer-note">every call carries a pass it signed; this page signed you in there, and this
                    tab keeps the pass, renewing it as it runs out, until you sign out or close the tab</span>
                : <span className="muted small">every call carries a pass it signed; this page asks the <code>aip</code> command on this machine for
                    the one <code>aip login</code> keeps, and the runs it starts are that person's too</span>}</dd>
            <dt>signed in</dt>
            <dd data-testid="server-signed-in">
              {signedIn.pass === null ? <>nobody: run <code>aip login</code> in a terminal on this machine{" "}
                                          <button type="button" onClick={() => { void signIn().renew(); }}>Try again</button></>
                : <><code>{signedIn.who?.user ?? "yes"}</code>{signedIn.who?.user_id && <span className="muted small"> (id <code>{signedIn.who.user_id}</code>)</span>}
                    {config.hosted && <>{" "}<button type="button" onClick={() => { void signIn().signOut(); }}>Sign out</button></>}</>}
            </dd>
            {signedIn.pass !== null && signedIn.who?.roles && (
              <>
                <dt>AIP roles</dt>
                <dd data-testid="server-roles">
                  {signedIn.who.roles.length === 0 ? <span className="muted">none: everyone signed in may run the built-in procedures, and nothing else</span>
                    : signedIn.who.roles.map((role, i) => <span key={role}>{i ? ", " : ""}<code>{role}</code></span>)}
                  {" "}<span className="muted small">as the server reads them from the pass; the identity provider's administrator hands them out</span>
                </dd>
              </>
            )}
          </>
        )}
      </dl>
      {signedIn.access === null && !config.hosted && <form onSubmit={(e) => { e.preventDefault(); void save(); }} className="fields">
        <label className="field">bearer token
          <input type="password" aria-label="bearer token" value={bearer} autoComplete="off"
                 onChange={(e) => setBearer(e.target.value)} />
          <span className="muted small">
            What this page sends: needed off localhost, and for pin and retire (the <code>publish</code> scope).
            Kept for this tab's session only. Runs use the CLI's own token (<code>aip config --token</code>).
          </span>
        </label>
        <div className="actions">
          <button type="submit">Save</button>
          <button type="button" onClick={() => { setBearer(""); setToken(null); setAsked((n) => n + 1); setNote("Cleared."); }}>Clear</button>
        </div>
      </form>}
      {note && <p className="muted" data-testid="server-note">{note}</p>}
      {error && <p className="error" role="alert">{error}</p>}
    </article>
  );
}

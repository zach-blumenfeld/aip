import { useState, useSyncExternalStore } from "react";
import { api, describe, serverUrl, setToken, signIn, token } from "../api/client";
import { consoleConfig } from "../api/console";

/** The server this console was started for, and the bearer token this browser sends it (never beyond the
 *  session, so it lives in sessionStorage). The server itself is fixed by `aip-console --server URL` (or
 *  `aip config`), since the runs the console starts are recorded on it too. A server with an identity provider
 *  takes no token: the page shows who is signed in with the `aip` command, and their AIP roles. */
export function Server() {
  const signedIn = useSyncExternalStore(signIn().subscribe, signIn().snapshot);
  const [bearer, setBearer] = useState(token());
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const config = consoleConfig();

  const save = async () => {
    setError(null);
    setNote(null);
    setToken(bearer || null);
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
            {config.local
              ? <>the local server: <code>aip</code> starts it on this machine when a command needs it, and it stops when idle</>
              : <>from <code>aip-console --server</code>, else <code>aip config</code>; the page calls it directly</>}
          </span>
        </dd>
        <dt>runs</dt><dd>by <code>aip {config.aip.version}</code> (language {config.aip.language}) on this machine, in <code>{config.workdir}</code></dd>
        {signedIn.access !== null && (
          <>
            <dt>identity provider</dt>
            <dd><code data-testid="issuer">{signedIn.access.issuer}</code>{" "}
              <span className="muted small">every call carries a pass it signed; this page asks the <code>aip</code> command on this machine for
                the one <code>aip login</code> keeps, and the runs it starts are that person's too</span></dd>
            <dt>signed in</dt>
            <dd data-testid="server-signed-in">
              {signedIn.pass === null ? <>nobody: run <code>aip login</code> in a terminal on this machine{" "}
                                          <button type="button" onClick={() => { void signIn().renew(); }}>Try again</button></>
                : <><code>{signedIn.who?.user ?? "yes"}</code>{signedIn.who?.user_id && <span className="muted small"> (id <code>{signedIn.who.user_id}</code>)</span>}</>}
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
      {signedIn.access === null && <form onSubmit={(e) => { e.preventDefault(); void save(); }} className="fields">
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
          <button type="button" onClick={() => { setBearer(""); setToken(null); setNote("Cleared."); }}>Clear</button>
        </div>
      </form>}
      {note && <p className="muted" data-testid="server-note">{note}</p>}
      {error && <p className="error" role="alert">{error}</p>}
    </article>
  );
}

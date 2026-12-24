import { useState, useSyncExternalStore, type ReactNode } from "react";
import { browserSignIn, serverUrl, signIn, tokenSignIn } from "../api/client";
import type { SignInState } from "../api/signin.ts";

/** A sentence with its `commands` as code. */
export function inCode(sentence: string): ReactNode {
  return sentence.split("`").map((part, i) => (i % 2 ? <code key={i}>{part}</code> : <span key={i}>{part}</span>));
}

/** The hosted console's sign-in screen (aip#35): what the page opens on when its server wants to know who is
 *  calling and does not yet, in place of every page. How the person signs in is the server's choice: a server
 *  with tokens takes one here; a server with an identity provider sends the person to the provider and back
 *  (`ProviderSignIn`). */
export function SignInScreen() {
  const provider = useSyncExternalStore(signIn().subscribe, signIn().snapshot);
  return (
    <article className="sign-in" data-testid="sign-in">
      <h1>Sign in</h1>
      {provider.access !== null ? <ProviderSignIn state={provider} /> : <TokenSignInForm />}
    </article>
  );
}

/** A server with tokens: the person pastes theirs. One the server accepts opens the catalog (the screen goes
 *  once `tokenSignIn()` says `in`); one it refuses stays here with the server's sentence. */
function TokenSignInForm() {
  const state = useSyncExternalStore(tokenSignIn().subscribe, tokenSignIn().snapshot);
  const [token, setToken] = useState("");
  const [asking, setAsking] = useState(false);
  const submit = async () => {
    setAsking(true);
    try { await tokenSignIn().signIn(token); } finally { setAsking(false); }
  };
  return (
    <>
      <p>
        <code data-testid="sign-in-server">{serverUrl()}</code> wants a token. Whoever runs the server hands them out; paste yours here.
      </p>
      <form className="fields" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        <label className="field">token
          <input type="password" aria-label="token" value={token} autoComplete="off" autoFocus
                 onChange={(e) => setToken(e.target.value)} />
          <span className="muted small">
            Sent to that server and nowhere else. This browser keeps it until you sign out, so a new tab does not ask again.
          </span>
        </label>
        {state.problem && <p className="error" role="alert" data-testid="sign-in-problem">{state.problem}</p>}
        <div className="actions"><button type="submit" data-testid="sign-in-submit" disabled={asking}>Sign in</button></div>
      </form>
    </>
  );
}

/** A server with an identity provider (aip#55): the button sends the browser to the provider, which signs the
 *  person in and sends it back to the page that was asked for (api/browser.ts). A sign-in that came back with no
 *  pass (refused, or not the one this page started) says why, here; so does a browser that cannot be sent. */
function ProviderSignIn({ state }: { state: SignInState }) {
  const [leaving, setLeaving] = useState(false);
  const [cannot, setCannot] = useState<string | null>(null);
  const start = async () => {
    setLeaving(true);
    setCannot(null);
    try { await browserSignIn().begin(); }
    catch (e) { setCannot(e instanceof Error ? e.message : String(e)); setLeaving(false); }
  };
  const problem = cannot ?? state.problem;
  return (
    <div data-testid="sign-in-provider">
      <p>
        <code data-testid="sign-in-server">{serverUrl()}</code> uses an identity provider (<code>{state.access?.issuer}</code>), so every
        call needs to come from someone it has signed in.
      </p>
      {problem && <p className="error" role="alert" data-testid="sign-in-problem">{inCode(problem)}</p>}
      <div className="actions"><button type="button" data-testid="sign-in-start" disabled={leaving} autoFocus onClick={() => { void start(); }}>Sign in</button></div>
      <p className="muted small" data-testid="sign-in-how">
        Signing in takes you to the identity provider and brings you back to this page. This tab keeps the sign-in until you sign out
        or close it; a new tab signs in again, and the identity provider does not ask for your password while it still knows you.
      </p>
    </div>
  );
}

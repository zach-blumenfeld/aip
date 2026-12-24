import { useState, useSyncExternalStore, type ReactNode } from "react";
import { serverUrl, signIn, tokenSignIn } from "../api/client";
import type { SignInState } from "../api/signin.ts";

/** A sentence with its `commands` as code. */
export function inCode(sentence: string): ReactNode {
  return sentence.split("`").map((part, i) => (i % 2 ? <code key={i}>{part}</code> : <span key={i}>{part}</span>));
}

/** The hosted console's sign-in screen (aip#35): what the page opens on when its server wants to know who is
 *  calling and does not yet, in place of every page. How the person signs in is the server's choice: a server
 *  with tokens takes one here; a server with an identity provider signs people in itself (`ProviderSignIn`). */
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

/** A server with an identity provider. The page cannot sign anyone in there yet, so this says what does: the
 *  console on one's own machine, signed in with the `aip` command. The browser sign-in (aip#55, milestone 7)
 *  takes the place of the sentence and its note: a "Sign in" button here that starts it, and a `PassSource` for
 *  `signIn()` (api/client.ts, `hostedPass`) that hands the page the pass it ends with. */
function ProviderSignIn({ state }: { state: SignInState }) {
  return (
    <div data-testid="sign-in-provider">
      <p>
        <code data-testid="sign-in-server">{serverUrl()}</code> uses an identity provider (<code>{state.access?.issuer}</code>), so every
        call needs to come from someone it has signed in.
      </p>
      <p data-testid="sign-in-how">To sign in, {inCode(signIn().how)}.</p>
      {state.problem && <p className="muted small" data-testid="sign-in-problem">{inCode(state.problem)}</p>}
    </div>
  );
}

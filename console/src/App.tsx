import { Catalog } from "./views/Catalog";
import { FolderProcedure, Procedure } from "./views/Procedure";
import { Source } from "./views/Source";
import { Diff } from "./views/Diff";
import { Run } from "./views/Run";
import { Studio } from "./views/Studio";
import { RunPage, Runs } from "./views/History";
import { Audit } from "./views/Audit";
import { Server } from "./views/Server";
import { useSyncExternalStore } from "react";
import { signIn } from "./api/client";
import { consoleConfig, isFolderMode } from "./api/console";
import { rolesText, type SignInState } from "./api/signin.ts";
import { href, useRoute, type Route } from "./router";

export function App() {
  const route = useRoute();
  const folder = isFolderMode();
  // Nothing is held on an open server, one with tokens, or a folder: the header and the pages are as they were.
  const signedIn = useSyncExternalStore(signIn().subscribe, signIn().snapshot);
  const signedOut = !folder && signedIn.access !== null && signedIn.pass === null;
  return (
    <>
      <header>
        <a href={href({ page: "catalog" })}><strong>aip console</strong></a>
        <nav className="top-nav">
          <a href={href({ page: "catalog" })}>{folder ? "procedure" : "catalog"}</a>
          {!folder && <a href={href({ page: "studio" })}>studio</a>}
          <a href={href({ page: "run" })}>run</a>
          <a href={href({ page: "runs" })}>history</a>
          {!folder && <a href={href({ page: "audit" })}>audit</a>}
        </nav>
        {folder ? <span className="muted server-link" data-testid="console-target">folder {consoleConfig().folder}</span>
                : <a className="muted server-link" data-testid="console-target" href={href({ page: "server" })}>{consoleConfig().server}</a>}
        {!folder && signedIn.access !== null && signedIn.pass !== null && <SignedIn state={signedIn} />}
      </header>
      <main>{folder ? <FolderPage route={route} /> : signedOut && route.page !== "server" ? <SignInNotice state={signedIn} /> : <ServerPage route={route} />}</main>
    </>
  );
}

/** Who is signed in to a server with an identity provider, and their AIP roles as the server reads them. */
function SignedIn({ state }: { state: SignInState }) {
  const roles = rolesText(state.who);
  return (
    <a className="muted signed-in" data-testid="signed-in" href={href({ page: "server" })} title="who the server takes this page's calls to come from, and their AIP roles">
      <span data-testid="signed-in-user">{state.who?.user ?? "signed in"}</span>
      {roles && <> · <span data-testid="signed-in-roles">{roles}</span></>}
    </a>
  );
}

/** The server wants a pass and there is none: how to sign in, in place of pages that could only show refusals. */
export function SignInNotice({ state }: { state: SignInState }) {
  return (
    <article className="sign-in" data-testid="sign-in" role="alert">
      <h1>Nobody is signed in</h1>
      <p>
        <code>{consoleConfig().server}</code> uses an identity provider (<code>{state.access?.issuer}</code>), so every call
        needs to come from someone it has signed in. To sign in, {inCode(signIn().how)}, then try again.
      </p>
      {state.problem && <p className="muted small" data-testid="sign-in-problem">{inCode(state.problem)}</p>}
      <div className="actions"><button type="button" data-testid="sign-in-again" onClick={() => { void signIn().renew(); }}>Try again</button></div>
    </article>
  );
}

/** A sentence with its `commands` as code. */
function inCode(sentence: string) {
  return sentence.split("`").map((part, i) => (i % 2 ? <code key={i}>{part}</code> : <span key={i}>{part}</span>));
}

function ServerPage({ route }: { route: Route }) {
  switch (route.page) {
    case "catalog": return <Catalog />;
    case "procedure": return <Procedure reference={route.ref} view={route.view} />;
    case "source": return <Source reference={route.ref} path={route.path} />;
    case "diff": return <Diff name={route.name} a={route.a} b={route.b} />;
    case "run": return <Run reference={route.ref} studio={route.studio === true} />;
    case "studio": return <Studio key={route.ref ?? ""} reference={route.ref} />;
    case "runs": return <Runs route={route} />;
    case "run-detail": return <RunPage id={route.id} />;
    case "audit": return <Audit name={route.name} />;
    case "server": return <Server />;
    case "missing": return <p className="error">No page at <code>{route.hash}</code>.</p>;
  }
}

/** A folder has no server behind it: its procedure, local runs of it, and this machine's run files of it. */
function FolderPage({ route }: { route: Route }) {
  if (route.page === "catalog") return <FolderProcedure />;
  if (route.page === "run") return <Run />;
  if (route.page === "runs") return <Runs route={route} />;
  if (route.page === "run-detail") return <RunPage id={route.id} />;
  return (
    <p className="muted" data-testid="folder-mode">
      This console runs the folder <code>{consoleConfig().folder}</code> locally, with no server: there is no catalog, source
      view or audit. Start it with <code>--server URL</code> for those; here you can read the <a href={href({ page: "catalog" })}>procedure</a>,{" "}
      <a href={href({ page: "run" })}>run</a> it and see its <a href={href({ page: "runs" })}>runs</a>.
    </p>
  );
}

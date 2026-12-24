import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { signIn, tokenSignIn } from "./api/client";
import { loadConsoleConfig } from "./api/console";
import { TOKEN_KEY } from "./api/token.ts";
import "./styles.css";

const root = createRoot(document.getElementById("root")!);

/** A hosted page (aip#35): the server says whether it uses an identity provider; one with tokens is then asked
 *  about the token this browser keeps, so a new tab opens signed in, and hears of a sign-in or a sign-out in another. */
async function startHosted(): Promise<void> {
  await signIn().start();
  if (signIn().snapshot().access !== null) return;
  await tokenSignIn().start();
  window.addEventListener("storage", (e) => { if (e.key === null || e.key === TOKEN_KEY) void tokenSignIn().start(); });
}

// The console's process (or, for a hosted page, the `console.json` beside it) says which server (or folder) this
// page is for before anything renders; a server with an identity provider is then asked nothing before the page
// has the pass of whoever is signed in (api/signin.ts).
loadConsoleConfig().then((config) => (config.hosted ? startHosted() : config.mode === "server" ? signIn().start() : undefined)).then(
  () => root.render(<StrictMode><App /></StrictMode>),
  (e: unknown) => root.render(<p className="error" role="alert">{e instanceof Error ? e.message : String(e)}</p>),
);

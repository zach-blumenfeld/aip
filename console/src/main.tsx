import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { signIn } from "./api/client";
import { loadConsoleConfig } from "./api/console";
import "./styles.css";

const root = createRoot(document.getElementById("root")!);

// The console's process says which server (or folder) this page is for before anything renders; a server with an
// identity provider is then asked nothing before the page has the pass of whoever is signed in (api/signin.ts).
loadConsoleConfig().then((config) => (config.mode === "server" ? signIn().start() : undefined)).then(
  () => root.render(<StrictMode><App /></StrictMode>),
  (e: unknown) => root.render(<p className="error" role="alert">{e instanceof Error ? e.message : String(e)}</p>),
);

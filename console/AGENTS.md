# AGENTS.md (console)

The repository's `AGENTS.md`, one level up, is the one to read first: the tracking
issues, the conventions and the release rules all hold here. This file says only what differs for
`console/`.

## What this folder is

The console for AIP, the npm package `aip-console`: the catalog, each procedure as a step graph
with its source, the Studio, the run console, history and the audit queries. It was a repository of its own
(`aip-console`) through 0.8 and moved here at plan milestone C1 with its history (`git log --
console/`). One small Node launcher (`bin/aip-console.mjs`) serves the built page and runs
procedures through the `aip` CLI on this machine; the aip server serves no UI. The package
installs two commands, `aip-console` and `aip-inspector` (the old name, kept one more release).

It never vendors the Python package: the launcher runs whatever `aip` is on the PATH, and the
e2e harness runs this checkout's (`AIP_REPO`, default `..`) behind `uv run`.

## Map

| Path | What's there |
|---|---|
| `bin/aip-console.mjs` | the launcher: `--static DIR`, which serves nothing and writes the hosted, read-only console (the built page and a `console.json` naming the server, aip#35; `README.md`, "Hosted, read-only"); else arguments, `aip --version` against `MINIMUM_AIP`, the `/console/*` endpoints (run, agent, resume, cancel, procedure, graph, record, runs, wake, pass, settings, and the Studio's open, check, read, documents, build, edit, undo and save, which keep a working directory per open Studio under one temporary directory, the draft's folder in it and the copies Undo puts back), the static server; loopback only; and the driver of a run the model answers (`nextOf`: `aip agent --answer` at every pause but a person's step, plan C6). Its header comment lists every endpoint |
| `src/api/` | `types.ts` the shapes the page reads (the server's replies, the run record); `client.ts` the server's API, called directly; `console.ts` what the page is for (the launcher's `/console/config`, or on a hosted page the `console.json` beside it: `isHosted()`), the launcher's endpoints and the CLI's JSON lines; `token.ts` a hosted page's sign-in to a server with tokens (aip#35): the token the browser keeps until sign-out, and whose it is and what it allows as `GET /whoami` says; no DOM; `signin.ts` the page's sign-in to a server with an identity provider (aip#55): a `PassSource` gives the current pass (the launcher's `/console/pass`, which runs `aip login --pass`; a hosted page's is `browser.ts`), asked at start, after a 401 and when the source says the pass is about to run out, and `GET /whoami` says who it is for; no DOM, so `test/` imports it; `browser.ts` a hosted page's own sign-in at the identity provider (aip#55): the authorization-code flow with PKCE as a public client, the redirect address (`redirectAddress`), the pass, its renewal token and the id token kept in `sessionStorage`, renewal, and sign-out by way of the provider's `end_session_endpoint`; the tab's address is handed in, so no DOM either; `store.ts` where the server says its store is (`store` of `GET /health`), in the words `aip config` prints, which the Server page shows; no DOM |
| `src/graph/` | **the step graph**, the procedure page's main view and the Studio's: `bundle.ts` (a bundle's graph read as steps and loops, each with its sections and ways out; the card canvas's model until C4 deleted the canvas), `model.ts` (steps as nodes, a loop as a node of its own, the bundle's control edges as arrows: `ENTERS` into a body, `CONTINUES` back to the loop, the loop's exit; built on `bundle.ts`), `kinds.ts` (what a step of each kind is in plain words, and its glyph: what the graph shows under a step's name in place of the keyword), `layout.ts` (a layered layout done per level, innermost loop first: a loop's body hangs beside its loop node like an indented block, and the exit carries straight on past it; down or right), `dataflow.ts` (who produces and who reads each key; the graph draws the arrows of the key or step picked), `traffic.ts` (a run's path over the graph from its history, and many runs folded into traffic). `graph.css` its styles, which read the page's palette (`--Start` ... `--End`, `--loop`, `--data`, `--accent`, `--warn`, `--bad`). `views/StepGraph.tsx` draws it (with `notes` pinned to nodes, the Studio's) and imports only React and this folder, since the VS Code preview bundles the two (E3); `views/Steps.tsx` is the section with its modes and the run's path, `views/Traffic.tsx` reads the runs |
| `src/highlight/` | `textmate.ts`, a small TextMate tokenizer, and `Code.tsx`, which runs it over the grammar and the colours of `../editors/vscode` (imported at build time: there is no copy of the grammar or of a keyword list here) |
| `src/studio/` | the Studio's logic, no DOM: `edit.ts` (the field edits as text edits at the spans `aip compile --json` gives: a description, a label, a bar, a cap, an `Until`, a way out), `chat.ts` (the `--progress` lines in words, the questions of the person's step, the scripts a draft lacks, the scripts a run wrote). `docs/studio.md` is the design |
| `src/record/model.ts` | a run's flat history nested under its loops, pass by pass, and the words for why a pass ran and why a loop ended |
| `src/run/answers.ts` | a form's fields as the JSON `aip run --inputs` and `aip resume --answers` take, and the rows a list answer is ticked from |
| `src/run/human.ts` | a procedure's `Task_Agent` steps: the run console's person-step picker, nothing ticked to begin with (plan C6) |
| `src/views/` | the pages: `Catalog`, `Procedure` (and `FolderProcedure`), `Studio` (C4: the chat, the graph, the forms, Source, Settings, Undo, save and publish), `StudioChat` (a turn per message, a run's stream, the human form, the review and the diff), `StudioForm` (the form of the node picked), `Source`, `Diff`, `Run`, `History` (the list and one run), `Record` (the record view both run pages share), `Audit`, `Server`, `SignIn` (the hosted page's sign-in screen: a token for a server with tokens; for one with an identity provider, the button that starts the browser sign-in, and why the last one gave no pass) |
| `test/` | `npm test`: node's test runner over the modules above that need no browser, on fixtures written by the real compiler and server (`test/fixtures/`) |
| `e2e/` | `npm run e2e`: Playwright specs and the harness. `prepare.mjs` writes `.aip-e2e/` from `../examples/language`, `model.mjs` is a decision model that answers from marks in the text (`[angry]`, `[unsure]`, `[break:WORD]`), `agent.mjs` a stand-in chat model for `aip agent --answer` (the console's driven runs; `AIP_AGENT_MODEL_*` point at it) that answers build_procedure's and edit_procedure's tasks from a script, `aip.ts` runs the checkout's CLI, `global-setup.ts` publishes; `playwright.config.ts` starts the two models, the aip server and two consoles, then a stand-in identity provider (`../tests/provider.py`), a second aip server that trusts it and a console against that one, which `access.spec.ts` runs against (its own project, `access`), then a third aip server, with tokens, and the hosted console: the folder `--static` writes, served by `static.mjs` under a path of its own, which `hosted.spec.ts` runs against (project `hosted`); its last tests point that page at the server with the identity provider and sign in through the stand-in provider's own sign-in page (`--redirect` registers the page's address there; `ana` reads, `tim`'s passes last four seconds) |
| `docs/studio.md` | the Studio's design: the chat that runs procedures, the forms, the boundary, the backend seam |
| `../docs/archive/console/` | the historical plans; current plans are issues |
| `CHANGELOG.md` | the console's changelog |

## Conventions that differ

- **Node 24, npm** (22.18 is the least for `npm test`, which runs TypeScript as it is). `npm
  install` to set up; `npm run typecheck && npm test && npm run e2e` must pass before a commit
  that touches this folder. The e2e suite needs `uv` (whose `uv sync` installs Relate, `relate-db`,
  into the checkout's `.venv`; the server it starts stores in it) and a browser (`npx
  playwright install chromium`, or `PLAYWRIGHT_CHANNEL=chrome`).
- **Keep dependencies few.** Add a library only when a milestone names the need: the graph
  layout, the diff and the grammar tokenizer are hand-rolled for that reason. There is no
  runtime dependency: the launcher is Node's standard library and the page is built.
- **The modules `test/` imports** (`graph/*.ts`, `studio/*.ts`,
  `highlight/textmate.ts`, `record/model.ts`, `run/answers.ts`, `run/human.ts`, `api/signin.ts`, `api/browser.ts`, `api/token.ts`, `api/store.ts`, and `api/console.ts` for `hostedServer`) import each other with the `.ts` extension and use only
  syntax node can strip (no enums, no parameter properties), so they run under node unbuilt.
- **Where the console and the runtime disagree, the runtime wins**: `../docs/cli-json.md` for the
  CLI's JSON, `../docs/server-design.md` and `../src/aip/server/app.py` for the API,
  `../docs/language/bundle.md` for the graph the step graph reads. Fix the console in the same
  commit as the change it follows.

## Versioning and releasing

The console has its own version (`package.json`, kept in step with `package-lock.json` by `npm
version X.Y.Z --no-git-tag-version`) and its own tag, `console-vX.Y.Z`; it tracks the runtime
release it targets. `MINIMUM_AIP` in `bin/aip-console.mjs` is the oldest `aip` the launcher
accepts and moves when the console starts to depend on something newer in the CLI's JSON or the
server's API. `PASS_AIP` beside it (`0.10.0`) is what signing in to a server with an identity
provider needs; `MINIMUM_AIP` moves to it in the 0.10.0 release prep, once the checkout's `aip`
says 0.10.0 (the launcher would refuse the e2e harness's `aip` before that).

Releases are cut by `.github/workflows/console-release.yml`, run by hand after the release PR is
merged: it builds and packs from `console/`, pushes the tag, **stages** the version on npm with
trusted publishing (no token), and cuts a GitHub Release from the matching `## [X.Y.Z]` section
of `console/CHANGELOG.md`. A staged version is not installable until the maintainer approves it
with 2FA on npmjs.com (or `npm stage approve <stage-id>`); `target: dry-run` rehearses without
uploading or tagging. An agent's job is prep only: set the version, finalize the changelog
(one `## [X.Y.Z] — <date>` section, the heading format is awk-matched), open the PR. Never build,
tag, stage, approve or publish by hand. npm's trusted publisher for `aip-console` has to name
this repository and `console-release.yml` (it named the old repository's `release.yml`).

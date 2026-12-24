# aip-console

The console (formerly inspector) for [AIP](https://github.com/zach-blumenfeld/aip): the catalog, each
procedure as a step graph with its source, the Studio, the run console, history and the audit
queries. It is an npm package with its own small Node process; the aip server serves no UI.

```
npx aip-console                                     # the server `aip config` names (`local` included)
npx aip-console --server http://localhost:8000      # or a server by its address
npx aip-console ./some-procedure-folder             # or one folder, with no server
```

A team can also host it once, read-only, as static files at a shared address: `npx aip-console --static
DIR --server URL` writes them ([Hosted, read-only](#hosted-read-only)).

The package installs two commands, `aip-console` and `aip-inspector`, which are the same. The process
serves the page on `http://localhost:4280/` (`--port`), and:

- **the page calls the server directly** for the catalog, the runs and the audit queries: nothing is
  proxied. The aip server answers CORS for loopback origins, where the console runs (`aip server
  --allow-origin` adds others). When the server is the one `aip config server local` names, which `aip`
  starts on demand and stops when idle, the console wakes it when the page finds nothing answering.
- **runs go through the `aip` CLI on this machine.** Starting a run spawns `aip run <name> --progress`;
  answering a pause, or retrying a failed step, spawns `aip resume <run-id> --progress`. Each JSON line
  the CLI prints (aip's `docs/cli-json.md`: one per history entry, then the paused, done or error
  object) is relayed to the page as it arrives, over a server-sent event stream. Cancel kills the CLI
  and the scripts it started. So scripts run here, next to the data: their files land in the working
  directory (`--workdir`, default the current one: start the console in the folder a procedure's
  files are in, or name it, since a run started from `console/` looks for `source/` there); a `Decide` is answered by the decision model this
  machine's `aip config` names; and the CLI records the run on the server itself, as agent `console`
  in the browser tab's session. The CLI is started from an empty directory and given the working
  directory as `--workdir`, so a folder there named like a published procedure does not turn a
  catalog run into a folder's.

With a program directory (one holding `procedure.aip`) instead of a server, the console shows that
folder's procedure, compiled by the CLI each time the page opens, runs it locally and unrecorded, and
lists this machine's runs of it; the catalog, source and audit pages are hidden.

At startup the console runs `aip --version` and refuses to start if `aip` is missing or older than
`0.9.0` (`uv tool install 'agent-instruction-protocol[server]'`, or the aip repo's installer): it
reads bundles, pauses that carry tasks and the 0.9 run record, which date from that release. `--aip
PATH` (or `AIP_BIN`) picks another `aip` than the one on the PATH.

The console's process answers only pages on this machine: it listens on 127.0.0.1, refuses a foreign
`Host` (DNS rebinding) and any post that is not same-origin JSON, since a post starts a run.

## Pages

Routes are hash-based.

- `#/` **catalog**: the published names with the revision each runs as, search by what a procedure
  does, and a toggle that lists the *drafts* apart (bundles the server holds with no revision, because
  a run of a folder or an `.rl` file was recorded against them).
- `#/p/<name>[@rev]` **procedure**: its steps as the **step graph** (control flow, data flow or run
  traffic: `?view=data` or `traffic`), drawn down or to the right, then what `aip info` says (when to use it, inputs, result, what its scripts require), and
  the name's revisions with pin and retire. A draft opens as `#/p/bundle:<bundle id>`.
- `#/studio[/<ref>]` the **Studio**, for people who do not code: a chat that builds and changes the
  procedure, the step graph beside it, and forms for field edits, on a revision, a draft, or (with no
  reference) a new procedure; saving drafts. Below.
- `#/p/<ref>/files[/<path>]` **source**: `procedure.aip` as it was stored, in the colours of the
  grammar the VS Code extension ships, and the bundle's files. `#/p/<name>/diff[/<a>..<b>]` compares
  two revisions file by file, with a line diff for each changed text file.
- `#/run[/<ref>]` **run console**: a field per input, the steps as the CLI reports them, the run's
  record as it stands at each stop, and a form per pause. A pause may carry several tasks at once
  (the passes of a `For` batch waiting at one step): they are shown together and answered together.
- `#/runs` **history**, filtered by procedure, status, agent, session, user, and draft or published
  (the address carries the filters); `#/runs/<id>` is **one run**: its path over the step graph,
  beside its record.
- `#/audit` the server's **audit queries** as lists, with their parameters as filters.
- `#/server` the console's server, and a bearer token for this tab; on a server with an identity
  provider, who is signed in and their AIP roles in place of the token; on a hosted page, whose token
  the browser keeps (or who signed in at the identity provider), what it allows, and the way to sign out.

### A server with an identity provider

Such a server (aip's `docs/server-design.md`, Auth) wants a pass on every call: a short-lived token
its identity provider signed. Sign in with the `aip` command on this machine, `aip login`, and start
the console as usual: the page asks the launcher for the current pass (`GET /console/pass`, which
runs `aip login --pass`), at the start and again whenever a call answers 401, and sends it on its own
calls; the runs it starts go through the same `aip`, so they are yours too. The header shows who is
signed in and their AIP roles as the server reads them (`GET /whoami`). The lists hold what those
roles allow, and a call they do not allow shows the server's sentence, which names the role it
needs. With nobody signed in the page says to run `aip login`. This needs aip 0.10.0 or newer.

The launcher answers loopback callers only, as it always has, and anything on this machine that can
reach it can start runs as you; from 0.10 it can also read your pass. On a machine you share with
people you do not trust, do not leave a console running.

### Hosted, read-only

The launcher answers loopback only, on purpose: its endpoints run `aip` on that machine. So a team
with a shared server hosts the page instead, as static files with no process behind them:

```
npx aip-console --static ./site --server https://aip.example.com
```

writes the built page into `./site` with a `console.json` beside `index.html`, and serves nothing.
Any web server can host the folder, under any path (the page's own files are linked relatively).

```json
{
  "server": "https://aip.example.com"
}
```

`server` is the AIP server as the browser reaches it: an `http(s)` address; a path on the page's own
host (`"/api"`); or `""` (what `--static` writes with no `--server`), the page's own address, for a
reverse proxy that serves the page and the server from one. The page reads the file when it opens, so
changing the server is an edit to it, with no rebuild. That file is how the page knows it is hosted:
it asks for `console.json` first, and the launcher answers `{"launcher": true}` there, which sends the
page on to `GET /console/config` as before. The server has to let the page's origin call it
(`allow_origins`), unless both are behind one address: aip's `docs/deploying.md`, "A hosted, read-only
console", has both setups.

What differs on a hosted page:

- **It reads.** Run and the Studio are not in the header, the links to them are gone from a
  procedure's and a run's page, pin and retire are not offered, and `#/run` and `#/studio` say that
  they need `aip-console` on your own machine. The page calls no `/console/*` endpoint.
- **Signing in is a screen of its own.** The page asks the server who it takes the caller for (`GET
  /whoami`). A server with tokens refuses, and the page opens on the sign-in screen in place of every
  page: a box for the token and nothing else. A token the server accepts opens the page that was
  asked for; one it refuses stays on the screen with the server's sentence. An open server answers,
  and the page opens on the catalog with nothing to sign in to.
- **The browser remembers the token until you sign out** (`localStorage`, for the page's origin), so
  a new tab or a reload does not ask again; "sign out" in the header forgets it, in every tab. A
  token the server stops accepting is forgotten at the next call, and the screen says why. (The
  console on your own machine is as it was: a token typed on the Server page, kept for the tab's
  session.)
- **The header says who is signed in and what the token allows**, as the server says (`GET /whoami`:
  the token's name, and its scopes): `zach · may read, record runs and publish`, or `signed in ·
  read only` for the read-only token, which has no name.
- **On a server with an identity provider** (aip#55) the sign-in screen has one button. It sends the
  browser to the identity provider, which signs the person in and sends it back to the page that was
  asked for: the authorization-code flow with PKCE, as a public client, with the `client_id` the
  server's `/health` names and the scopes `aip login` uses (`openid profile email offline_access`).
  The redirect address is the page's own, with no query, no `#...` and no `index.html`
  (`https://console.example.com/team/console/`); that address is what gets registered at the
  provider, as a redirect address and a post-logout one, and the page's origin as an allowed web
  origin, since the page fetches the provider's discovery document and calls its token endpoint from
  the browser. The page has to be on https (or localhost), or the browser gives it no SHA-256 for
  the challenge, and the screen says so.
  - The tab keeps the pass, the token that renews it and the id token in `sessionStorage`
    (`aip.pass`): a reload stays signed in, a new tab signs in again (the provider does not ask for
    a password while its own session lasts), and nothing outlives the tab.
  - The pass is renewed with the renewal token before a call when under 30 seconds of it are left
    (a quarter of its life, for a pass that lasts under two minutes), and when a call answers 401,
    which is then sent once more. A renewal the provider refuses returns to the sign-in screen with
    the reason; a provider that does not answer signs nobody out while the pass lasts.
  - The header shows the user and their AIP roles (`GET /whoami`), with "sign out": the tab forgets
    all three and the browser goes to the provider's `end_session_endpoint`, when it has one, and
    back to the page. That ends the person's session at the provider for that browser.
  - A sign-in the provider refuses, or one that comes back with a `state` that is not the one the
    tab sent (the code is then not used), is a sentence on the sign-in screen.

It needs an aip server 0.10.0 or newer, for `GET /whoami` with a token's scopes.

### The step graph

The procedure page's main view. Steps are nodes that say their kind in plain words with a glyph
("model decides", "runs a script", "agent task", "branches", "combines answers"; the keyword is the
tooltip); a `For` or a `Loop` is a node of its own ("for each item", "repeats until") with the steps
of its body beside it; the arrows are the bundle's control edges: `NEXT`,
a route's `BRANCH`es and its `BELOW` (the confidence check) labelled, the way into a loop's body,
`CONTINUES` along a rail back to the loop. Every cycle is a loop node, so no other arrow goes back.
Two ways between the same two steps are one arrow that names both (`< 0.9 · angry`). Click a node,
a step's or a loop's, to read what it reads and produces and the lines of `procedure.aip` that wrote
it. It has three modes:

- **control flow**: the above.
- **data flow**: a dashed arrow per producer and reader with the keys it carries (off `PRODUCES`
  and `READ_BY`; a loop reads the list it runs over, the answer its `Until` watches and the key it
  collects, and hands its item to its body), and under the graph a table of every key, who
  produces it and who reads it, with the source class on a route's read: whose answer steers it.
  Pick a step, or a key in the table, to see its arrows alone.
- **run traffic**: the runs the server holds of this revision, folded over the graph. An arrow is as
  thick as the share of runs that took it and carries their count; a step's badge is the runs that
  reached it, red when some failed there; a table lists every step with the runs that reached it,
  wait at it and failed there. A run counts once on an arrow however many passes took it.

A **direction** toggle draws any of them down or to the right, and is remembered. Down, the steps
share the row with what `aip info` says; to the right they take the whole row.

**A run's page** draws the same graph with the run's path: the steps it reached and the arrows it
took are heavy, an arrow a loop repeated carries how many times (`×3`), and the step a paused run
waits at, or a failed one stopped at, is marked. The run console draws it too, at every stop. The
history does not say which arrow an entry left by, so the graph does: a route's entry names where
it went, every other step has one way out, and a loop's own entry leaves by its exit line
(`src/graph/traffic.ts`).

In folder mode all of it is drawn from `aip compile --json`, and traffic counts this machine's runs
of the folder as it compiles now.

### The Studio

For a person who does not code (`docs/studio.md` is the design). It opens on a revision or a draft
(`edit in the studio` on its page) or on a new procedure, and is three things on one page:

- **A chat that runs procedures.** The first message on a new procedure is a brief, with the
  documents it should follow dropped on the pane (saved under the draft's `assets/docs/`) and, if
  the person likes, the procedure's name; it runs `build_procedure`, and the chat model `aip agent`
  asks answers its pauses from outside the run (`aip agent --answer`, one call per pause, no tools),
  all but `ask_user`, which is the person's. With no name given, the model names the procedure after
  what it handles. The pane shows each step as it runs in plain words ("read the documents",
  "compiled it"). When the procedure's rules leave something open the run stops at `ask_user` and the
  questions arrive as a form in the pane; the answers go back through `aip resume`, and the model goes
  on. When it ends the pane shows
  the review (with what each script touches outside the working directory) and the diff of
  `procedure.aip`, and the draft is what it wrote. Every later message runs `edit_procedure` on the
  draft with the instruction. **Undo** takes a whole run back. The runs are recorded as agent
  `studio`, so History shows what the model did.
- **The scripts the model wrote, shown before they run.** A draft with scripts a run wrote lists
  them under "scripts the model wrote, read before you run or publish", with their text; the first
  Save draft or Publish of it asks once that they were read (again only if a later run changes them).
- **The graph beside it**, the step graph in control or data flow, drawn again after every run and
  every edit. A step with errors, or one whose script the draft does not have ("needs a script": a
  script is code, so a developer writes it), is marked on the graph.
- **Forms for field edits.** Click a step or a loop: its description, a `Task_Agent`'s prompt, a
  question's wording, an answer's labels (a label renamed in its place is renamed on the routes that
  branch on it), a route's confidence bar, where each way out leads among the steps there are, a
  loop's cap, its `Until` and what it does at the cap. Each is a text edit of `procedure.aip` at the
  span the compiler gave it (`src/studio/edit.ts`), which the console's process formats (`aip fmt
  --stdin`) and compiles (`aip compile --check --json --partial --stdin`) before the graph is drawn
  again, so the compiler is the only rule book. A new step, a loop or a rewire is asked of the chat.

**Source** opens `procedure.aip` in the grammar's colours, with the compiler's diagnostics;
**Settings** holds the chat model (endpoint, key, model name, a line per provider; `aip config
agent`) and the decision model, written through the console's process; a key is never shown, and a
model the environment sets (`AIP_AGENT_MODEL_URI`, `AIP_AGENT_MODEL_NAME`, `AIP_AGENT_MODEL_KEY`)
says so, since the environment wins. With no key for it the chat is closed and
says why. Only a clean compile is saved: **Save draft** uploads the bundle with no revision (`aip
publish --draft`), and **Publish** gives that draft the next revision of its name. Form edits that
are not saved stay in this browser.

### A run's record

The record is the run's history as the runtime wrote it; the page answers what the raw JSON leaves a
reader to work out. Every step says how long it took, and the run where its time went (its steps,
the model, waiting on agents). A decision says which model answered and how sure it was of each
answer; a task says which agent and session answered it and after how long; a route says what it
read, where it went, and whether its confidence check fired and on what numbers; an aggregate says
how each answer counted and which the probability bar turned. The passes of a loop are nested under
the loop, each with the test that let it run, and the loop says why it ended (its condition held,
its items ran out, it hit its cap). A run of a draft wears a `draft` badge, in the list and on its
page.

## Developing

```
npm install
npm run build                                          # dist/, which bin/aip-console.mjs serves
node bin/aip-console.mjs --server http://localhost:8000
```

For hot reload, keep that process running and start Vite beside it: `npm run dev` serves the page on
`http://localhost:5173/` and proxies `/console` to the console's process (`CONSOLE`, default
`http://localhost:4280`).

To have a server with something in it, from the repository root (one level up):

```
uv run aip server --port 8000
AIP_SERVER=http://localhost:8000 uv run aip publish examples/language/billing-support-agent
```

## Tests

`npm test` runs node's test runner over the modules that need no browser: the grammar tokenizer on
the example programs, the bundle's graph read as steps and loops and the step graph's model and
layout on graphs the compiler printed, the Studio's field edits on the examples' source and its chat
in words, data flow, a run's path and traffic, a run's history nested under its loops on records the
server kept, the forms' typing, the launcher's reading of what `aip` prints. Node 22.18 or newer (it runs the TypeScript as it is).

`npm run e2e` drives the real thing and needs this repository's `aip` (`AIP_REPO`, default `..`)
synced with `uv sync` (which installs Relate, `relate-db`), and `uv`. Before anything starts,
`e2e/prepare.mjs` writes a fresh `.aip-e2e/`: an `aip` on the consoles' PATH that runs the
checkout's CLI, and procedures copied from `../examples/language` (two revisions of
`billing-support-agent` whose escalate script files its ticket under the run's working directory and
fails, or stalls, when the message asks it to; the loop examples as shipped). Then the bundle is
built and five processes start: `e2e/model.mjs`, a decision model with the TypeSafe API shape that
answers from marks in the text it is given (`[angry]` picks a label, `[unsure]` lowers the
confidence, `[break:WORD]` fails the questions that mention WORD); `e2e/agent.mjs`, a stand-in agent
model (Chat Completions) that answers `build_procedure`'s and `edit_procedure`'s tasks from a
script, writing a support-inbox procedure and then adding a step to it; an `aip server` on a Relate store
under `.aip-e2e/`; the console against it; and the console on the first revision's folder. Three more
are for a server with an identity provider (`access.spec.ts`, the `access` project): a stand-in
provider (`../tests/provider.py`, which signs passes with a key it makes, approves every `aip login` as
`zach`, a runner of `lending_*`, and has a sign-in page of its own for a browser, where the hosted
page's specs sign in as `ana`, who also audits `lending_*`, or as `tim`, whose passes last four
seconds), a second `aip server` whose config names it, and a console against
that server whose `aip` keeps its sign-in in a config file under `.aip-e2e/`. Two more are
for the hosted console (`hosted.spec.ts`, the `hosted` project): a third `aip server`, with tokens,
which asks callers on this machine for one too, and `e2e/static.mjs`, a plain web server over the
folder `aip-console --static` wrote, under a path of its own. Each process has a port of its own,
which an environment variable moves (`e2e/aip.ts`: `AIP_E2E_PORT`, ..., `HOSTED_AIP_E2E_PORT`,
`HOSTED_CONSOLE_E2E_PORT`). Global
setup publishes the procedures. The CLI runs with its own `AIP_HOME` and no `AIP_CONFIG`, so nothing
on your machine changes what the specs see.

The `console` project covers the step graph (each mode and both directions on billing-support and
ticket-triage, a run's path through a `For` of three passes; it photographs each into
`.aip-e2e/screenshots/`), the procedure page, the Studio (a brief and a dropped document through
`ask_user` to a compiled draft, a label changed on its form, a step added by the chat and undone,
save and publish, the forms of a route and a loop, a missing script, the settings), the source view
and the diff, the run page (an agent that decides, a model that decides and a check that
fires, a failing script and its retry, a loop, a loop at its cap, several tasks at once), history
with its filters and the record of a run, drafts, the audit queries, and the launcher itself (an old
`aip` on the PATH, `aip config`, the loopback guards). The `folder` project runs a folder with no
server. The `hosted` project opens the hosted page: the sign-in screen with no token, a refused
one, an accepted one, sign out and a new tab; that Run and the Studio are not offered; and every read
page, with no call to a launcher. Then it points the same page at the server with the identity
provider and signs in through the provider's page: back on the page that was asked for with the user
and roles in the header, every read page, a new tab, sign out, a pass that runs out and is renewed, a
pass the server refuses, a renewal the provider refuses, a sign-in the person refuses and one that
comes back with another `state`.

First time: `npx playwright install chromium`, or skip the download and drive an installed Google
Chrome with `PLAYWRIGHT_CHANNEL=chrome npm run e2e`.

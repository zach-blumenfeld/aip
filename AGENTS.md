# AGENTS.md

Instructions for AI agents working **on** this repository. If you are an agent being asked to
*use* AIP, read `skills/aip/SKILL.md` (running a procedure, and writing one) instead.

## What this repo is

The Agent Instruction Protocol (AIP), an open standard for reliable agent workflows: portable like
a skill, enforced like code. A task is written once as a procedure, a small graph of steps in the
AIP language; any agent runs it through the CLI, MCP or the Python SDK, the runtime enforces the
steps as written, and every run is recorded. AIP is not a harness or an orchestration framework and
does not replace one. The README is the source for positioning: when this file and the README or
`docs/` disagree, they win, and this file is fixed in the same commit.

Three things are built here:

- **`agent-instruction-protocol`** (PyPI; `src/aip/`): the `aip` command and the Python SDK, with
  the compiler that turns a procedure's folder into a bundle (one `.rl` file), the runtime that
  runs it, `aip agent`, `aip mcp`, `aip server` and the `aip` skill. The module and the command are
  `aip`; the distribution has the long name because PyPI blocks `aip` as a look-alike.
- **`aip-console`** (npm; `console/`): the web console, with its own version, changelog and release
  workflow, and nothing of it in the Python build. `console/AGENTS.md` says what differs there.
- **The VS Code extension** (`editors/vscode/`), built as a `.vsix`.

0.9.2 is the current release and `main` is the branch to work from. The YAML format of 0.8 and
before, the separate `aip-spec` package and the old `aip-console` repository are retired: nothing
here reads them, `docs/upgrading.md` is for people coming from them, and `docs/archive/` keeps
their documents.

## Repo map

| Path | What's there |
|---|---|
| `pyproject.toml` | the one package, `agent-instruction-protocol`; Python 3.14 or later; its `[tool.hatch.build.targets.wheel.force-include]` puts `examples/` and `skills/aip/` into the wheel under `aip/compiler/`; `testpaths` is `tests` |
| `src/aip/client/` | the `aip` command (`cli.py`, a thin wrapper over the SDK), `config.py` (the per-user config: server, token, the sign-in `aip login` keeps for each server, decision-model key, batch, `aip agent`'s model; the identity from `AIP_AGENT`/`AIP_SESSION`), `bundles.py` (the bundle cache every run runs from, `~/.aip/bundles/<id>.rl`, and the refs a catalog name resolved to), `local.py` (the local server `aip config server local` points at: started by the first request that finds none, stopped when idle), `runs.py` (run files and their listing, the outcome objects of `docs/cli-json.md`, the `--progress` lines, the step table `aip runs <id>` prints), `server.py` (the HTTP client; its docstring lists every call the server must answer, the contract `aip.server.app` implements), `login.py` (signing in to a server with an identity provider: `aip login`'s device flow, the pass kept per server address in the config and renewed before a call, the service account of `AIP_CLIENT_ID`/`AIP_CLIENT_SECRET`; `tests/test_login.py`, against the stand-in provider of `tests/provider.py`, whose browser sign-in, the one the hosted console's e2e signs in through, `tests/test_provider.py` checks) |
| `src/aip/model/` | the execution engine: `procedure.py` reads a bundle's graph behind a Relate connection (one Cypher query per thing a step or loop needs; `Procedure.load(bundle)` puts a verified bundle in an in-memory store), `steps.py` is what each step kind does (and the loop head, the batched request), `engine.py` the run loop (`Engine`, `Run`, loop frames, `For` passes as cursors run in batches, pauses, the record), `types.py` the type checks and the error kinds, `answers.py` the answer objects of spec 2.4, `resolver.py` the decision-model interface and the scripted test resolver, `typesafe.py` the TypeSafe resolver, `cache.py` the files unpacked once per bundle id, `environment.py` the `Requires` check and the script cap (`script_timeout`, `AIP_SCRIPT_TIMEOUT`, 300 s). The engine never calls a chat model; `tests/test_scripts.py` holds `scripts=False` and the script cap |
| `src/aip/server/` | `aip server` (`docs/server-design.md`): `store.py` is the store, bundles, revisions, drafts and runs in one graph and the one body of Cypher over it; `backends/` the two adapters it runs through (`relate.py`, one file, the default; `neo4j.py`); `app.py` the FastAPI app, which never runs a procedure and checks every call by the server's state (open, tokens, or an identity provider); `access.py` the identity provider's side of that, and the only module that imports the JWT library (`pyjwt`): the `Verifier` that checks a caller's pass against the provider's public keys, and `may`, the pure function that says what the roles in a pass (`aip:publish`, `aip:run:<pattern>`, `aip:audit:<pattern>`) allow on a procedure's name, which `app.py` asks at each route; it stores nothing; `audit.py` the named audit queries (`aip audit`), built-ins only (`GET /audit` lists no others; the server keeps no query of anyone's), each scoped to the procedure names asked for and, with an identity provider, to those the caller may audit; `builtins.py` the hook that publishes the bundles shipped in the package, and `bundles/` the four that ship, `make_procedure.rl`, `build_procedure.rl`, `edit_procedure.rl` and `assist.rl` (what `aip agent` drives), each compiled from its folder under `examples/language/` (its docstring has the command to run when a folder changes); `search.py` BM25; `config.py` the TOML (its `[access]` table turns the identity provider on, and is refused beside a token) and `.env` |
| `src/aip/agent.py`, `src/aip/chat.py` | `aip agent` (`docs/agent.md`): a chat model outside the run drives the built-in `assist` (`examples/language/assist`), `run` then one model call and one `resume` per pause, no tools. `agent.py` is that loop and nothing else (one function, which `docs/agent.md` shows verbatim; a session is read from the record, `--session` or `AIP_SESSION`). `chat.py` is the one Chat Completions client and the plumbing around it (the message a pause becomes, parsing, refusals, the work reported). `Client.ask` is its SDK call, the MCP tool `agent` its MCP one. `aip agent --answer` has the model answer one pause of any run. `tests/test_agent.py` drives it with a scripted stand-in model |
| `src/aip/sdk.py` | `aip.Client`, the runtime as a library (`docs/sdk.md`): resolves a target (folder, `.rl`, catalog name) into the bundle cache, runs it through the engine, writes the run file at every stop and records the stop on the configured server; the typed results (`Paused` with its `Task`s, `Done`, `RunError`, `Description`, ...) |
| `src/aip/mcp.py` | `aip mcp`, the SDK as an MCP server (`docs/mcp.md`): seven tools (`search`, `describe`, `compile`, `run`, `resume`, `agent`, `pull`) and `publish`, which is off unless `--publish` or `--tools` asks for it, each one `Client` call answering with the CLI's object; the MCP client's name is the run's `agent`. The one module that imports the MCP SDK (`mcp` 2.x: `MCPServer`, not 1.x's `FastMCP`); `tests/test_mcp.py` drives it in process, over stdio and over HTTP; `examples/agents/mcp-smoke/` is the example client |
| `tests/` | the runtime's tests: `test_engine.py` is the engine's, `test_cli_json.py` checks every example in `docs/cli-json.md` against the CLI's real output, `test_sdk.py` the SDK and that every `aip` command calls it; `served.py` is the real server in process over an in-memory store, which the client's tests run against, in each of the server's three states (the `server_state` fixture); `provider.py` is a stand-in identity provider that signs passes with a key made in the test, so no real one is needed (`test_provider.py` checks it; a real one, Keycloak, was used once, for the walk-through in `docs/deploying.md`); `tests/server/` is the server's own suite, run over both backends (Neo4j when `NEO4J_URI` is set): `test_contract.py` the HTTP contract through the client, `test_access.py` the passes a server with an identity provider accepts and refuses and what each role allows at each call, `test_queries.py` every query in `docs/language/queries.md`, the audit queries, the export and what the store keeps of a run, `scenes.py` the store they read; `test_local_server.py` starts the on-demand local server as a real process; `test_login.py` signs the client in against the stand-in provider (`aip login`, renewal, the service account); `test_skill.py` holds the skill to the CLI (every command and flag it shows exists, its example compiles, `aip skill install`) and the copies of the language page to each other; `test_make_procedure.py` runs `make_procedure` and fails when a shipped bundle is not its folder's |
| `src/aip/compiler/` | **where the language lives**: `keywords.py` (every keyword with its aliases, the executable copy of the spec's glossary; the type vocabulary), `lexer.py`, `parser.py` (recursive descent; `ParseError` in `errors.py`), `syntax.py` (the tree every later pass reads), `checker.py` (every check of spec 2.2 to 2.5 as diagnostics; `CODES` is the spec's code table), `graph.py` (the bundle's graph, spec 3; the schema is `docs/language/bundle.md`), `bundle.py` (compile a folder, the bundle id, write, read with verification, export), `relate.py` (the one module that imports the engine, `relate`, the `relate-db` package, and knows the `.rl` suffix), `formatter.py` (canonical form), `skill.py` (`aip export --skill`: a procedure as a plain Agent Skill, rendered from the graph), `cli.py` (`aip compile`, `export`, `fmt`, dispatched from `aip.client.cli`), `resources.py` (finds the example programs and the `aip` skill in a checkout or a wheel), `agents.py` (the agent skills directories `aip skill install` writes to). `LANGUAGE_VERSION` is in `language.py`; `docs/language/compiler.md` walks the stages, code to output. The language's tests are `tests/test_parse.py`, `test_errors.py`, `test_format.py`, `test_check.py`, `test_bundle.py`, `test_export_skill.py` |
| `editors/vscode/` | the VS Code extension: the grammar (`syntaxes/`), `src/compiler.js` (runs `aip compile --check --json --stdin`, no `vscode` import), `src/extension.js` (squiggles, status bar, the graph preview's panels, the compile/run/publish/import commands), `src/preview.js` and `src/terminal.js` (their logic, no `vscode` import), `src/webview/` (the preview: the console's step graph from `console/src/graph` and `console/src/views/StepGraph.tsx`, control and data flow, down or right, bundled with React by `esbuild.mjs` into `dist/preview.js`), `icons/` (the `.aip` file icon); `npm install && npm run build && npm test` (esbuild; node's test runner over the tokenizer harness, a one-error fixture and the preview rendered over the compiler's graph, against `uv run aip`); `npm run package` writes `aip-lang.vsix`; `dist/`, `node_modules/` and the `.vsix` are not committed |
| `console/` | the web console, the npm package `aip-console` (Node, React, Vite; its own `package.json`, `CHANGELOG.md` and `AGENTS.md`): `bin/aip-console.mjs` the launcher that serves the page and runs procedures through the `aip` CLI (and with `--static DIR` writes the hosted, read-only console, static files for any web server: `docs/deploying.md`), `src/graph/` the step graph (control flow, data flow, run traffic, a run's path; `bundle.ts` the bundle's graph read as steps and loops; `graph.css` its styles; the extension's preview bundles it with `views/StepGraph.tsx`), `src/studio/` the Studio's field edits at the compiler's spans and its chat's words, `src/highlight/` the tokenizer that colours `procedure.aip` from `editors/vscode`'s grammar, `src/views/` the pages (`Studio.tsx`: a chat that runs `build_procedure` and `edit_procedure` through the `aip` CLI, the step graph, forms for field edits; `console/docs/studio.md`), `test/` its unit tests (`npm test`), `e2e/` its Playwright suite against this checkout's `aip` (`npm run e2e`); `pyproject.toml` keeps it out of the sdist |
| `scripts/` | `fresh-venv.sh` installs this package in a fresh venv as a user would, compiles an example and starts `aip server` from that install; CI runs it on every push |
| `docs/archive/` | what nothing current reads: the 0.8 YAML format's prose (`specification-0.8.md`), the 0.6a0 plan, the 0.9 plan questions and first-use reviews, the console's old plans. The language's spec is `docs/language/spec.md` |
| `skills/aip/` | the one skill: `SKILL.md`, how an agent finds and runs a procedure, answers a pause and writes one, and `references/language.md`, the language on one page. `aip skill install` writes it into an agent. Reviewed line by line, keep diffs small. The language page has three copies, because a bundle carries only its own folder's files: `make_procedure/assets/language.md`, `build_procedure/references/language.md` and `edit_procedure/references/language.md`, all under `examples/language/`. `tests/test_skill.py` fails when one differs, and a change to the page means compiling those three again (the commands are in `src/aip/server/builtins.py`) |
| `examples/language/` | the example programs, which must compile and be in the formatter's form; `make_procedure`, `build_procedure`, `edit_procedure` and `assist` also ship as built-in bundles |
| `examples/agents/mcp-smoke/` | a small MCP client that drives `aip mcp` |
| `docs/language/` | the language: `spec.md` (normative), `runtime.md` (what running a procedure requires), `bundle.md` (the graph's schema), `compiler.md`, `queries.md` (Cypher over procedures and runs), `limitations.md`, `no-expressions.md` (why there are none), `end-to-end.md` (worked scenes), `relate/` (Relate's reference docs, a snapshot), `sources.md` (notes from building 0.9: what was verified about Relate and the decision model, then a dated log by milestone) |
| `docs/` | design and reference: `running.md`, `agent.md`, `deploying.md` (the three setups: on your machine, Bolt for Neo4j Browser, shared across teams; for a shared server, its three states, open, tokens or an identity provider, with a walk-through for Keycloak, and the hosted console), `server-design.md` (with why every run is local to its client), `sdk.md`, `mcp.md`, `cli-json.md`, `upgrading.md`; `figures/` and `slides/` are the diagrams and the technical deck, each with a README |
| `CHANGELOG.md` | the Python package's changelog; the console's is `console/CHANGELOG.md` |
| `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md` | how people report a problem, propose a change and send a pull request, and the conduct expected |
| `install.sh` | the one-command installer: uv, `agent-instruction-protocol` (pinned by `AIP_REF`, which moves with each release; the `[server]` extra it names is empty), `aip config server local` when no server is set, the `aip` skill, `aip skill prune` |
| `.github/workflows/release.yml` | the release workflow, below |
| `.github/workflows/console-release.yml` | the console's release workflow: builds from `console/`, tags `console-vX.Y.Z`, stages `aip-console` on npm for the maintainer's approval (`console/AGENTS.md`) |
| `site/` | the pages at https://aipgraph.org: the home page is plain HTML and CSS, loading nothing from other sites; the blog is `blog/` (its list, and one folder per post, whose pages load their font from Google Fonts), and a short address such as `ai-child-safety/` is a folder that forwards to a post; `build.py` puts them, `install.sh` and the demo in `site/dist/` (not committed), and `--serve` previews it |
| `.github/workflows/site.yml` | deploys `site/` to GitHub Pages; run by hand, and by both release workflows as their last job |
| `.github/workflows/tests.yml` | CI: pytest and the fresh install on Linux and Windows, the examples' canonical form, the extension's build and tests, the console's build, unit tests and Playwright suite |

## Conventions

- **Python, built with `uv` and `hatchling`.** `uv sync --group dev` to set up; `uv run pytest -q`
  at the root runs every test and must pass before any commit. No `pip install`, no
  `python -m venv`. Relate is the `relate-db` dependency from PyPI, so `uv sync` installs it;
  the bundle and engine tests skip only in an environment without it.
- **One package, one version.** `pyproject.toml` is the only pyproject; `aip --version` prints one
  line, `aip <version> language <language version>`.
- **Change the language in one place and let the tests find the rest.** `docs/language/spec.md`
  is normative and its glossary is the only list of keywords in prose; `keywords.py` is the
  executable copy, and a keyword or alias added to one is added to the other in the same commit.
  The examples under `examples/language/` must parse and be in the formatter's form (`aip fmt
  --check examples/language`, which CI runs: formatting a procedure changes its bundle id).
- **A change does one thing.** If a test has to change for a behaviour the work was not meant to
  change, stop and write it down in the issue instead of adjusting the test.
- **Plans live in issues, not in the repo.** Each release has an open tracking issue
  (`Tracking X.Y.Z`) that lists what is in it, what is undecided and the release prep. A larger
  release also gets a plan issue, in the format of the closed
  [#29](https://github.com/zach-blumenfeld/aip/issues/29): context, rules, and milestones each
  naming the command that proves it. With a plan issue, a fresh agent implements one milestone per
  session: read "Context" and "Rules", then only the first unchecked milestone; run its proof, tick
  it, comment `Done <date>, commit <sha>: <one sentence>`, commit. Product-visible questions sit
  under "Open items" with a default; take the default and say so.
- **Milestone codes in comments and docstrings** (`R3`, `K1`, `C4`, `plan aip#29`) point at that
  closed plan. They are history; do not add new ones.

## Changing what a run does

A change to run semantics (how a step kind behaves, what a router reads, what a decision
writes, what the history records) is never one file. Before touching the code, list the
places below and change them in the same commit; the drift tests catch some, not all.

| Where | What to change |
|---|---|
| `src/aip/model/steps.py` | the step's behaviour; `engine.py` drives the loop, writes the pause and the record (`recorded_history` is the history a record shows: the engine's, plus the entries of the `For` passes still open in a run that stopped inside one; `aip.client.runs` posts and prints that); `procedure.py` reads the graph and changes only when `docs/language/bundle.md` does |
| `src/aip/server/store.py` | what the store keeps of the record: `run_properties`, `entry_properties` and `answer_rows` turn a posted run into nodes, so a field added to a history entry is added there, to the tables in `docs/server-design.md`, and to the queries in `docs/language/queries.md` that should see it |
| `docs/language/spec.md` and `docs/language/runtime.md` | the language and what running it requires: the same rule in words. This is the language: it moves `LANGUAGE_VERSION` unless the release is still unreleased |
| `skills/aip/SKILL.md` and `skills/aip/references/language.md` | the skill: what an agent is told a pause, an answer and an error look like, including the worked example at the end; and the language page, with its three copies under `examples/language/` (then compile `make_procedure`, `build_procedure` and `edit_procedure` again) |
| `docs/running.md`, `docs/cli-json.md`, `docs/server-design.md`, `README.md` | every walkthrough that narrates the old behaviour; grep for the old history `reason` values and the old wording |
| `tests/` | the assertions on history entries, `--progress` lines, and the checker's diagnostics |
| `CHANGELOG.md` | under `## [Unreleased]`, in the user's terms |

The audit queries (`src/aip/server/audit.py`) read the `Run`, `Entry` and `Answer` nodes, so a new
`reason`, error kind or `answered_by` value needs a look there too.

## Versioning

- **Package version** `X.Y.Z` in `pyproject.toml`, SemVer; before 1.0 a breaking change bumps the
  minor. Moves every release.
- **Language version** `X.Y` (`LANGUAGE_VERSION` in `src/aip/compiler/language.py`, `0.9` today).
  It is the package's `major.minor` at the last release that changed the language or what running
  it requires, so it can stay behind the package version. A bundle records it, and a bundle of
  another language version is refused, so a breaking change never goes in a patch release. An
  additive change (a new optional clause) may ride on a patch release without moving it.
- **A language change says in `docs/upgrading.md` what someone has to do** to the procedures they
  have. (`aip upgrade` is not a migration tool: it publishes the procedures the package ships to
  the configured server.)
- **The console** has its own version (`console/package.json`) and its own tag, `console-vX.Y.Z`
  (`vX.Y.Z` is the Python package's), and declares the oldest `aip` it works with (`MINIMUM_AIP` in
  `console/bin/aip-console.mjs`).

## Releasing

Releases are cut by the **`.github/workflows/release.yml`** workflow, **triggered manually**
(Actions → *Release to PyPI* → Run workflow) by a maintainer **after the release PR is merged to
`main`**. The workflow reads the version from `pyproject.toml` and refuses if the tag already
exists, builds the wheel and the sdist (`uv build`), tags `vX.Y.Z`, publishes
`agent-instruction-protocol` to PyPI with Trusted Publishing (the `release` GitHub environment),
and cuts a GitHub Release whose body is the matching `## [X.Y.Z]` section of `CHANGELOG.md`.

Running it with `target: testpypi` is the dry run for a new or changed workflow: same checks,
same build, the upload goes to test.pypi.org, no tag and no GitHub Release, and the run ends by
printing the `pip install` line to verify with. TestPyPI refuses a filename it has seen before,
so a failed dry run cannot be repeated at the same version: fix the workflow, then rerun with
the version temporarily suffixed `.dev1` on a scratch branch, or accept one dry run per version.

So an agent's job for a release is **prep only — never build, tag, or publish by hand:**

1. **Set the version** in `pyproject.toml` (`version = "X.Y.Z"`; SemVer, pre-1.0 → breaking
   changes bump the minor), then `uv lock`. Move `AIP_REF`'s default in `install.sh` to the same
   version.
2. **Finalize `CHANGELOG.md`**: roll `## [Unreleased]` into a single `## [X.Y.Z] — <date>`
   section (one section per release — the workflow extracts just that one). The `## [X.Y.Z]`
   heading format is **load-bearing** (awk-matched); leave a fresh empty `## [Unreleased]` above
   it.
3. Open the release PR to `main`. The maintainer merges it and triggers the workflow.

The release workflow deploys the site last. To deploy a change to the page between releases, the
maintainer runs *Deploy aipgraph.org* by hand; it refuses while `AIP_REF` names a version that is
not on PyPI.

Never move or force-push a published tag.

## When you're unsure

- For what a procedure may contain, `docs/language/spec.md` is the law and `aip/compiler/syntax.py`
  is the tree it parses to.
- For how a run moves, `docs/language/runtime.md` and `docs/cli-json.md`, with `docs/running.md` as the tour; for the server and its store, and why
  a run is local to its client, `docs/server-design.md`.
- For what the console reads, the same three: `docs/cli-json.md` (the launcher relays the CLI's
  JSON), `docs/server-design.md` (the page calls the API) and `docs/language/bundle.md` (the
  step graph draws it). A change to any of them that the console shows changes `console/` in
  the same commit.
- For what agents see, `skills/aip/SKILL.md` is the contract; a change to the runtime's
  behaviour that it describes changes it in the same commit.

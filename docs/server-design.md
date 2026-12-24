# The AIP server

What `aip server` is in 0.9: the catalog of published procedures and the record of their runs,
over one graph store. The language and what running it requires are `docs/language/spec.md` and
`docs/language/runtime.md`; the client's side of every call below is `src/aip/client/server.py`.
(Through 0.8 the server also stepped runs and stored skill folders, on Neo4j or a directory;
that design is in the git history of this file. The filesystem backend, its file lock and
`aip db` are gone.)

## 1. What the server does, and does not

- **It holds bundles.** A bundle is the compiled procedure, one `.rl` file (`docs/language/bundle.md`).
  The server stores its graph and gives it a *revision* under the procedure's name when it is
  published, or holds it with no revision, a *draft*, so that a run of a folder or a file can be
  recorded. A bundle is merged by its id, a hash of the source and files: storing one the store
  holds changes nothing.
- **It holds the record of runs.** Every run is local to its client: the client loads the bundle
  from its cache, calls the decision model itself, runs the scripts next to its data, and posts
  the run where it stopped. The server never runs a step, a script or a model, and holds no
  decision-model key.
- **It answers questions over both**, because they are one graph: a run's entries are tied to
  the steps of the procedure they ran (`docs/language/queries.md`).
- **It serves no UI.** The console is a client like the `aip` command.

### Why every run is local to its client

The server once ran a procedure's scripts (through 0.5) and stepped its runs (through 0.8). Both
moved to the client, for one reason: **work runs next to the data, and what is central is the
catalog and the record.** It is the split every CI system uses by design.

- **A script's files are on the client's machine.** A script reads `data/claims.csv` and writes
  `results/`. Run on a server of its own, as a real deployment has it, it reads files that are
  not there and writes results the client never sees; the run's state carries only the JSON a
  script returns. Server-side scripts worked only while the server and the agent shared a disk.
- **The client is a program, not the agent.** `aip` runs a script, asks the decision model and
  follows a route without involving the agent, which sees `aip run` take a while and then finish
  or stop at a step that is its own. A model's key and a person's credentials stay on the machine
  that already holds them; the server holds neither.
- **The client always calls; the server never calls back.** The same direction MCP settled on.
  With a run's state in the client's run file and its record in the store, the server keeps
  nothing in memory per run, so any replica can answer any request.
- **Trust is the catalog's, and it is checked.** A client runs the code a catalog hands it, as
  installing a skill does. Two things bound that: a bundle is addressed by an id that is the hash
  of its source and files, which the client verifies before it runs anything, and the server is
  one the client was pointed at (`aip config server`). So give the `publish` scope to people
  whose code your clients would run, and pin a revision where that matters. A catalog you do not
  trust, or a client you do not, is outside this design.

(This was the design note `docs/client-execution.md`, accepted 2026-10-17 for 0.6a0; its
reasoning is kept here and the note is gone. `docs/running.md`, "Scripts", has what a script is
given and what limits it.)

One process writes a store. With the Relate backend that is a rule of the engine (the server is
the only process on its file, readers included); with Neo4j several servers may share a database.
Section 3's "A Relate store over Bolt" is how a Bolt client and the server share a Relate file.

## 2. The HTTP API

`ref` is `name` (the pinned revision, else the newest live one), `name@<revision>` (that one,
retired or not) or `name@latest` (the newest live one, whatever is pinned). A reference the
store does not have is 404 `not_found` in one of three sentences, which every client command
passes on as it is: `no procedure 'billing-support'; did you mean `billing_support`?` (the
question when the name with `_` for `-` is published: a folder is `billing-support`, its
procedure `billing_support`), `no revision 7 of billing_support`, and `billing_support has no
live revision: all 2 are retired`.

**Retire wins over pin.** A retired revision does not resolve by name, pinned or not: retiring
the pinned revision clears the pin, and pinning a retired one is refused (409 `retired`). A
name whose every revision is retired stays in `GET /catalog` with `resolves` null and the
description of its newest revision (`aip list` prints `@- (retired)`); search, which covers what
names resolve to, no longer finds it. `name@<revision>` still names a retired revision, for the
runs that reference it, and its description says `retired: true`; the client refuses to run one
unless forced (`aip run name@rev --force`). Publishing its bundle again brings it back.

| Call | What it does |
|---|---|
| `GET /catalog` | every published name: `name`, `description`, `pinned`, `latest`, `resolves`, and `revisions` newest first (`revision`, `bundle_id`, `published_at`, `retired`) |
| `GET /catalog/search?q=&limit=` | published procedures by what they do, best first: `name`, `revision`, `bundle_id`, `score`, `description` |
| `GET /catalog/{ref}` | the description `aip info` prints (header, inputs, result, steps, loops) with `name`, `revision`, `bundle_id`, `draft`, `published_at`, `retired` |
| `GET /catalog/{ref}` with `Accept: application/octet-stream` | the bundle itself, an `.rl`, for `aip pull` and `aip get` |
| `POST /catalog` (the `.rl` bytes) | publish: verify the bundle, merge it by id, assign the next revision under its procedure's name. `{"name", "revision", "bundle_id", "existed"}`; a bundle that already has a revision keeps it (and is live again if it was retired); `existed` says the store held the bundle before |
| `POST /catalog/{name}/pin` `{"revision"}` | make the name resolve to a revision; `null` clears the pin; 409 `retired` for a retired one |
| `POST /catalog/{name}/retire` `{"revision"}` | stop the name resolving to a revision, and clear a pin on it |
| `POST /bundles` (the `.rl` bytes) | hold a bundle with no revision, a draft: `{"bundle_id", "name", "existed", "draft"}` |
| `GET /bundles?drafts=` | every bundle held, newest first, each with `draft` and its `revision` if it has one; `drafts=true` for the drafts alone |
| `GET /bundles/{bundle_id}` | describe a bundle by id, or with `Accept: application/octet-stream` hand it back |
| `GET /catalog/{ref}/graph`, `GET /bundles/{bundle_id}/graph` | the bundle's own graph as JSON: `name`, `revision`, `draft`, `bundle_id` and `graph`, the `nodes` and `edges` of `docs/language/bundle.md` in the shape `aip compile --json` prints, here with the source (`Procedure.source`) and each file's contents (`File.text`, or `base64`). What a page draws a procedure from and shows as its source, without opening an `.rl` |
| `POST /runs` (the run as JSON) | record a run where it stopped: the whole run each time, upserted by `run_id`. The bundle it names must be held (404 `unknown_bundle` otherwise). Replies `{"run_id", "user", "draft", "revision"}`: who the token stands for, and what the store holds the bundle as; on a server with an identity provider, `user_id` too, and the run's `name` is written as the name of the bundle's procedure whatever the client sent |
| `GET /runs?name=&status=&agent=&session=&user=&draft=&limit=` | runs, most recently started first (a run answered later keeps its place): `run_id`, `name`, `revision`, `bundle_id`, `status`, `draft`, `identity`, `started`, `finished`, `created`, `updated`, `entries`, and `result`, what a finished run ended with (null otherwise). `user` matches a run's `user` or its `user_id`, here and in the two calls below that take it |
| `GET /runs/{run_id}` | one run's record, as it was posted |
| `GET /audit` | the audit queries, the built-ins of `aip.server.audit`: each `query`, `description`, `builtin` (always true), `needs` (parameters it cannot run without) and `path` |
| `GET /audit/{query}?name=&agent=&session=&user=&draft=&window=&limit=&repeats=&key=` | one query's rows (section 4). `name` is a procedure's name or a pattern, in which `*` stands for any run of characters (`lending_*`). On a server with an identity provider, `X-AIP-Covered` lists the procedure names the answer covers when the caller's roles left out some of what was asked (section 4) |
| `GET /export/runs?name=&since=&agent=&session=&user=&draft=` | one Relate file holding the runs that match and the procedures they ran (`aip export runs`); `X-AIP-Runs`, `X-AIP-Procedures` and `X-AIP-Bundles` count them (a procedure's revisions and drafts are a bundle each); 404 when no run matches. `name` is a name or a pattern, and `X-AIP-Covered` is sent, as for an audit query |
| `GET /whoami` | who the server takes the caller for and what they may do: `{"user", "user_id", "roles", "scopes"}`. On a server with an identity provider, the name and the id from the pass and the caller's AIP roles (those starting `aip:`, after `roles_claim` and the `[access.roles]` map are applied), which is how the console shows who is signed in without reading the pass itself; `scopes` is null there, since roles decide. With tokens, `user` is the token's name or null, `user_id` and `roles` are null, and `scopes` is what the token allows, sorted: `["publish", "read", "run"]` for a named or the shared token, `["read"]` for the read-only one, which is how the hosted console's header says what a token allows. An open server answers nulls for the first three and all three scopes |
| `GET /health` | `{"aip", "language", "backend", "local"}`, with no token: how a client tells an aip server from whatever else answers on a port. A local server (section 6) adds its `pid`, and a server with an identity provider adds `access`, `{"issuer", "client_id"}`: where a client signs in, and as which application. To a caller who may read here it also says `store`, where the catalog and the runs are kept: the Relate file's absolute path (`/home/you/.local/share/aip/server/store.rl`), or for the Neo4j backend the address and, when it is not `neo4j`, the database (`bolt://127.0.0.1:7687`, `neo4j+s://xxxxxxxx.databases.neo4j.io, database lending`), never the user or the password. Who may read: anyone on an open server; with tokens, a token with the `read` scope, or a loopback caller unless `--no-localhost`; with an identity provider, anyone with a valid pass. Any other caller gets the answer without `store` and no error, so a bad token is never a 401 here. `aip config` and the console's Server page show it |

**An upload is read as a bundle is read anywhere** (`aip.compiler.read_bundle`): every file's
bytes against its hash, the source and files against the bundle id, and the stored graph against
the one the stored source compiles to. A file that is not a bundle, was edited by hand, or is of
another language version is refused with the bundle error's own kind (422 `not_a_bundle`,
`bundle_tampered`, `bundle_language_version`, `bundle_format`), and nothing is stored.

**A bundle handed back is the bundle's own subgraph**, read out of the store and written to a
new `.rl`. Its bytes differ from the file that was uploaded, and its id does not: the id is the
content's, and the client verifies what it receives the same way.

**Errors** are `{"error": {"kind", "message", "location"?, ...}}` with the status: 401
`missing_token`, `invalid_token` or `expired_token`, 403 `forbidden`, 404 `not_found` or `unknown_bundle`, 422
`invalid_request` or a bundle error's kind, 500 `internal`, and 503
`identity_provider_unreachable` when a pass names a key the server does not have and the
provider cannot be asked for it.

**Auth.** A server is in one of three states, which its config decides, and every call but
`GET /health` is checked the way its state says:

| State | Set by | What a call carries | What decides |
|---|---|---|---|
| Open | no token and no `[access]`: the default | nothing | nothing: every call is allowed, and no run has a `user` |
| Tokens | `token`, `read_token` or `[tokens]` | a bearer token | the token's scopes, the same for every procedure |
| Identity provider | `[access]` with `issuer` | a pass the provider signed | the roles in the pass and the name of the procedure the call touches |

A server uses tokens or an identity provider, never both: a config with `issuer` and any token
is refused at start. In every state `GET /whoami` says who the server takes the caller for and
what they may do, and the server answers CORS for pages on a loopback origin, where the console
runs, and for the origins in `allow_origins`. [`deploying.md`](deploying.md) has the three
states as an operator meets them, and a walk-through with Keycloak.

**Tokens.** A token has scopes, `read` (every GET), `run` (upload a draft, record a run) and
`publish` (publish, pin, retire), and may have a name. `--token` grants all three and
`--read-token` only `read`; the config file's `[tokens]` table gives one token per person
(`zach = "..."`), with every scope, and that name is the `user` of the runs recorded with it. A
loopback client needs no token even when one is set (`--no-localhost` turns that off). A token
is never limited to some procedures, and there is nothing between every scope and `read` alone:
anything finer is the identity provider's.

**An identity provider.** `[access]` in the config file names one, anything that speaks OpenID
Connect: `issuer`, its address, and `audience`, what a pass must be issued for.
The provider holds the users and their roles and signs a short-lived pass (a JWT) for each caller;
the server keeps none of that. It fetches the provider's public keys from the address in the
issuer's discovery document, keeps them in memory, and fetches them again when a pass names a key
it does not have, so a key rotated at the provider needs no restart. Every call but `GET /health`
then carries a pass, a loopback caller's too: none is 401 `missing_token` ("this server uses an
identity provider; run `aip login`"), one past its expiry 401 `expired_token`, and one whose
signature, issuer or audience does not hold 401 `invalid_token`, with the check that failed in
the message. The roles are read from the pass's `roles` (`roles_claim` names another field, as a
dotted path) and `[access.roles]` maps a provider's names onto AIP's. A server uses tokens or an
identity provider, never both: a config with `issuer` and any token is refused at start.
Nothing about a caller is stored or kept between requests; the key cache is all the server
remembers. `aip.server.access` is all of it, and the only module that uses the JWT library
(`pyjwt`, imported only when `issuer` is set).

**On such a server the roles in the pass decide every call**, by the name of the procedure the
call touches. There are three, they add up, and nothing takes a permission away:

| Role in the pass | What it allows |
|---|---|
| `aip:publish` | publish, pin and retire any procedure, and see every procedure. Not runs |
| `aip:run:<name or pattern>` | find and fetch the procedures it covers, upload drafts of them, record runs of them, and read one's own runs |
| `aip:audit:<name or pattern>` | read the procedures it covers and every run of them. It cannot record a run |

A pattern's `*` matches any run of characters: `aip:run:lending_*` covers every procedure whose
name starts with `lending_`, and `aip:run:*` covers all. A caller with no AIP role can do
nothing, with one exception: everyone signed in may find, fetch and run the four built-in
procedures (`make_procedure`, `build_procedure`, `edit_procedure`, `assist`), because `aip agent`
cannot work without `assist`. The scopes of a token are not looked at here.

| Call | What it needs |
|---|---|
| `GET /health` | nothing; `store` is in the answer only for a caller with a pass |
| `GET /whoami` | a pass |
| `GET /catalog`, `GET /catalog/search`, `GET /bundles` | a pass. The list holds what the caller may run or audit, all of it for `aip:publish`, and always the built-ins |
| `GET /catalog/{ref}`, its `.rl`, `GET /catalog/{ref}/graph` | run or audit on the name, or `aip:publish`, or a built-in |
| `GET /bundles/{bundle_id}`, its `.rl`, its graph | the same, on the name of that bundle's procedure |
| `POST /catalog`, `POST /catalog/{name}/pin`, `/retire` | `aip:publish` |
| `POST /bundles` (a draft) | run on the name of the uploaded bundle's procedure. A draft follows its name like everything else, and a copy of a built-in is no exception: the built-ins are run as published |
| `POST /runs` | run on the name of the bundle's procedure; a built-in needs only a pass |
| `GET /runs` | the caller's own runs (those whose `user_id` is theirs), and every run of the names the caller may audit. A filter narrows that and never widens it |
| `GET /runs/{run_id}` | the caller's own run, or audit on its procedure's name |
| `GET /audit` | an `aip:audit:` role, any one |
| `GET /audit/{query}`, `GET /export/runs` | audit on the procedures the answer is about: those `name` asks for that the caller may audit (section 4, "Whom an answer is about") |

A call the roles do not allow is 403 `forbidden`, and the message says who, what, on which
procedure and which role is missing: "ravi may not record a run of the procedure
'hr_onboarding': that needs the role `aip:run:hr_onboarding` (or one whose pattern covers that
name, such as `aip:run:hr_*`)". The error carries the same as fields: `needs`, the roles any one
of which would do, and `procedure`. A procedure the caller may not see is refused this way
whether or not it exists; one they may see and that does not exist is 404. The decision is a
pure function of the roles and the name (`aip.server.access.may`), so nothing about it is stored
or kept between requests, and a role added or removed at the provider counts from the caller's
next pass.

A refused `POST /runs` does not stop anything: the run happens on the caller's machine, so the
client reports the stop as not recorded, with the server's sentence, and the run goes on. The
server decides who fetches a procedure, whose runs it records and who reads them; it cannot stop
someone running a bundle file they already hold.

**Identity.** A run says who ran it: `agent` and `session` are the client's claim (`--agent`,
`AIP_AGENT`, `--session`, `AIP_SESSION`); `user` is the server's, the name of the token the run
was posted with, written into the record whatever the client sent, and `null` on an open server.
On a server with an identity provider `user` is the name in the caller's pass
(`preferred_username`, else `email`, else `sub`), and `user_id` is beside it: the pass's `sub`,
which stays the same when the name changes. No other server writes a `user_id`. A service
account's pass is read the same way, so its runs carry the name the provider gives the account
(`service-account-<client>` on Keycloak).
`agent_version` is beside them when the client gave one (`aip mcp` sends the MCP client's own
version): it is kept on the run and shown with it, and runs are filtered by `agent` alone.

**Draft or published** is the server's to say as well. A run is a *draft's* when the bundle it
ran has no revision in the store, and otherwise it is a run of the revision the bundle is
published as, whether the client ran it by name or from a folder that compiles to the same id:
`draft` and `revision` are written into the record at every stop from what the store holds, and
the reply carries them, so the client's run file says the same. A run recorded while its bundle
was a draft stays a draft's run once it is over; publishing the bundle later does not rewrite it.

## 3. The store

One graph. `src/aip/server/store.py` holds every statement, and both backends run them
unchanged.

A bundle's graph is stored exactly as `aip compile` wrote it (`aip.compiler.write_graph`: the
nodes and edges of `docs/language/bundle.md`, each node with `bundle_id` and `id`). Beside it the
server writes its own nodes, told from a bundle's by label:

| Node | Properties |
|---|---|
| `Name` | `name`, `pinned` (a revision, when one is pinned) |
| `Revision` | `id` (`name@revision`), `name`, `revision` (text), `number`, `bundle_id`, `published_at`, `retired` |
| `Bundle` | `bundle_id`, `name`, `description`, `stored_at`, `draft` (true until published), `described` (the description `GET /catalog/{ref}` returns, as JSON) |
| `Run` | `run_id`, `bundle_id`, `name`, `revision`, `draft`, `status`, `agent`, `agent_version` (when given), `session`, `user`, `user_id` (when the server has an identity provider), `started`, `finished`, `created`, `updated`, `position`, `batch`, `entries` (how many); when paused `paused_at`, `paused_since`, `tasks`; when failed `error` (the kind), `error_step`, `error_message`; `json` (the run without its history) |
| `Entry` | one per history entry: `run_id`, `bundle_id`, `seq`, `step`, `kind`, `pass`, `loop` (the innermost), `loops` (each enclosing loop and pass, `revise 0`), `at`, `seconds`; a `Decide`: `model`, `endpoint`, `model_seconds`, `history_sent`, `batched`, `batch_size`; a `Task_Agent`: `agent`, `session`, `waited_seconds`, and when what answering took is known, `work` (`reported` when the agent said so with `aip resume --work`, as `aip agent` does; `observed` only in a record an earlier 0.9 wrote), `model`, `tool_calls` (how many), `tokens` (the total), and `work_seconds`; a `Route`: `read`, `value`, `to`, `check_fired`, `check_reason`, `check_confidence`, `check_below`; an `Execute`: `script`; a loop's exit: `exit` (`until`, `items`, `times`, `cap`), `exit_where`, `iterations`; the first entry of a `Loop` pass: `until_holds`, `until_where`; `sha` and `json` (the entry as posted) |
| `Answer` | one per answer object an entry produced: `run_id`, `bundle_id`, `seq`, `step`, `name`, `value`, `source` (`measured`, `scripted`, `agent`, `aggregated`), `confidence`, `score`, `probabilities` (JSON); an aggregation's: `answers` (how many it judged), `held`, `barred` |
| `Meta` | `key: 'builtins'`, `offered` (the ids of the built-in bundles this store has been offered) |

| Edge | From → to | Meaning |
|---|---|---|
| `HAS_REVISION` | `Name` → `Revision` | |
| `OF` | `Revision` → `Bundle`; `Run` → `Bundle` | the bundle a revision is, the bundle a run ran |
| `HOLDS` | `Bundle` → `Procedure` | into the bundle's own graph |
| `HAS_ENTRY` | `Run` → `Entry` | |
| `THEN` | `Entry` → `Entry` | the next entry of the same run |
| `AT` | `Entry` → `Step` or `Loop` | the node of the procedure the entry ran |
| `GAVE` | `Entry` → `Answer` | |
| `ANSWERS` | `Answer` → `Question` or `Aggregation` | a decision's answer to its question; an aggregation's result |

A property whose value would be null is left out. A run is upserted whole at every stop: the
`Run` node is rewritten, and of the history only the entries that are new or changed are
written (each carries the hash of its JSON), so recording a long run is not quadratic in its
length. `GET /runs/{run_id}` rebuilds the record from `Run.json` and the entries' `json`, so
what comes back is what was posted, with the server's `user`.

A run paused inside a `For` is posted with the entries its passes have written so far, pass by
pass in input order, although the engine itself appends a pass's entries to the history only
when its batch completes (`docs/language/runtime.md`, The record). So a paused loop's work is
in the store while the run waits: its `Entry` and `Answer` nodes, the run's `entries` count,
and the audit queries over them. When a pass that was waiting moves on, the entries after it
shift, and those are the ones rewritten at the next stop.

Search is BM25 with Porter stemming (`aip.server.search`) over the name, description, `Use_When`
lines and step descriptions of the revision each name resolves to, in the server's memory, the
same on both backends; an exact name wins outright.

### Backends

- **Relate** (the default, `aip.server.backends.relate`). One file under the data directory,
  `~/.local/share/aip/server/store.rl` unless `--path` or `backend.path` says otherwise. No other process is needed. A connection belongs to the thread that opened it, so one
  worker thread owns it and runs every transaction in turn. **Nothing else can open the file
  while the server runs**, not even read-only: Relate allows one process on a single-file
  store, so `relate query` and `relate serve` on it answer `storage locked` until the server
  stops. To look inside a live store over Bolt, use the setup below.
- **Neo4j** (`aip.server.backends.neo4j`, `--backend neo4j`, `NEO4J_URI`, `NEO4J_USERNAME`,
  `NEO4J_PASSWORD`, `NEO4J_DATABASE`). For a shared deployment, Aura included. The driver's
  managed transactions; uniqueness constraints on the server's nodes and an index on
  `(bundle_id, id)` for each label of a bundle's graph.

`tests/server/` runs one suite over both (`NEO4J_URI` unset skips the Neo4j half):
`test_contract.py` is the API through the client, `test_queries.py` runs every query of
`docs/language/queries.md` and checks what the store kept of each kind of run.

### A Relate store over Bolt

(The steps for a person, in order, with how to go back: [`deploying.md`](deploying.md), "Explore the
data with Cypher". This section is why it works.)

To have the server and a Bolt client (Neo4j Browser, a driver, a notebook) on the same Relate
store at once, let Relate own the file and make the server one of its clients. This is Relate's
own answer to a second process needing the data: its CLI serves the store over Bolt and
serializes access. It needs the `relate` command (`curl -sSfL https://relatedb.ai/install.sh |
bash`); the `relate-db` package aip installs has no Bolt server.

```bash
relate serve --database ~/.local/share/aip/server/store.rl --bolt 7687 --auth neo4j:<password>
aip server --backend neo4j --uri bolt://127.0.0.1:7687 --user neo4j --password <password>
```

The server runs its Neo4j adapter, since Bolt is what that speaks, so `GET /health` says
`backend: neo4j` and its `store` is the Bolt address (`aip config`: `store:  neo4j at
bolt://127.0.0.1:7687`), not the file's path; the store is still the one `.rl` file, and a store the Relate backend wrote
opens this way unchanged. Anything else connects to the same `bolt://127.0.0.1:7687` with the
same credentials and may read and write, so treat it as you would the server's own database.
`relate serve` binds loopback and has no TLS: keep it there. The suite passes this way
(`NEO4J_URI=bolt://127.0.0.1:<port>` with `relate serve` on a scratch file, 70 passed on
2026-11-17 with `relate` 1.0.1); CI does not run it, since the CLI is not in the wheel.

### Built-in bundles

`aip.server.builtins.publish_builtins` runs when the app is built: each `.rl` shipped under
`aip/server/bundles/` that the store has not been offered before is published, and the store
remembers the ids it has been offered, so a built-in appears on a store's first start and is not
brought back after someone retires it. Four ship: `assist` (what `aip agent` drives), `build_procedure`
and `edit_procedure` (the Studio's and `assist`'s builders), and `make_procedure`, which has an
agent write a procedure from a description (each has its source under `examples/language/`; the
`.rl` in the package is that folder compiled, and a test fails when the two disagree). So `aip
list` on a store that has just been created shows the four at revision 1, and a package upgrade that carries a
changed one publishes it as the next revision on the server's next start. `aip upgrade` publishes
the same bundles from a client, as `aip publish` would, for a server that runs an older package
than the client; a bundle the server already holds keeps its revision.

## 4. Audit

`aip audit` asks the store questions by name (`src/aip/server/audit.py`, one Cypher statement
each, the same on both backends; "governance" is what the record, the pins and the retirements
add up to, and none of these decides who may do what, so the command says what it does). Every
query takes the same parameters: `name`, `agent`, `session`, `user` (a run's `user` or its
`user_id`) and `draft` filter the runs
(`draft=true` the runs of a bundle with no revision, `false` those of a published one), `window`
is how many of the most recent matching runs are looked at (default 100), `limit` how many rows
come back (default 50). `name` is a procedure's name or a pattern: `*` stands for any run of
characters, so `lending_*` is every procedure whose name starts with `lending_`, and `*` alone
is every procedure. `GET /export/runs` reads `name` the same way.

| Query | Rows |
|---|---|
| `confidence-fired` | per procedure, route and reason (`below`, `absent`): how often the route's `Confidence_Below` fired in the windowed runs, and in which |
| `failing-aggregations` | per aggregation: how often it was computed, how often it did not hold, how many answers its bar turned |
| `model-answers` | per question: how many answers the decision model gave, their mean and lowest confidence, the mean time of the call |
| `agent-work` | per `Task_Agent` step, who answered, the model and `work` (`reported` by the agent): how many tasks, their tool calls and tokens, most tokens first |
| `failing-scripts` | per `Execute` step and error (`script_failed`, `timeout`, `requires_unmet`): the windowed runs that stand failed there, the script, the latest message. A run that was resumed past the failure no longer counts: the record keeps where a run stands, not the attempts before |
| `untaken-branches` | branches of a route (its `Confidence_Below` line included) that none of the windowed runs took, in the bundles those runs ran |
| `repeated-cycles` | per `Loop` and how it ended (`until`, `times`, `cap`): the runs where it went round more than `repeats` times (default 1), and the most passes |
| `agent-routes` | routes an agent's answer steers (the source class on the route's `READ_BY` edge), with the runs through each |
| `missing-fields` | procedures whose header has no `Use_When`, `Do_Not_Use_When` or `Avoid` line, with how many of each it has |
| `empty-results` | procedures whose `End` returns only `Start` inputs |
| `unused-data` | keys a step produces, and questions a `Decide` asks, that nothing reads |
| `cycles` | every `For` and `Loop`: what bounds it and which keys its body produces again on every pass |
| `lineage` | for `key=`: every key it is derived from, how many steps back, and the steps that produce each, through a `For`'s collected list too |

The first six read the windowed runs. The last six read the revision each published name
resolves to (`name` narrows them; the run filters do not apply). Two 0.8 queries are gone with
the agent fallback: `manual-decisions` (no answer is given by hand) and `unmeasured-routes` (a
route an agent steers is a design, not a flag; `agent-routes` lists them).

**Whom an answer is about.** On an open server and on one with tokens, an audit query and an
export answer about every procedure `name` asks for. On a server with an identity provider they
answer about those the caller may also audit (an `aip:audit:` role covers the name):

| Asked | Answered |
|---|---|
| nothing named | everything the caller may audit; 403 `forbidden` for a caller with no audit role |
| one name | that procedure, or 403 `forbidden` when the caller may not audit it |
| a pattern, all of it within the caller's roles | the procedures it covers |
| a pattern wider than the caller's roles | the part the caller may audit, and `X-AIP-Covered` |
| a pattern wholly outside the caller's roles | 403 `forbidden`, never an empty answer, which would read as "nothing found" |

A pattern is wholly outside when it covers procedures and the caller may audit none of them, or
when it covers no procedure the store holds and no role of the caller's covers the pattern
itself: `hr_*` is refused to an auditor of `lending_*` whether or not there is an `hr_`
procedure, and is an empty answer to an auditor of `*` when there is none.

`X-AIP-Covered` is a response header listing the procedure names the answer covers, separated
by `, ` (`X-AIP-Covered: lending_loan_review, lending_refund`). It is sent exactly when the
caller's roles left something out: the store holds a procedure that was asked about (any
procedure, when nothing was named) and that the caller may not audit. An answer about
everything that was asked carries no such header, and neither does any answer of an open server
or one with tokens. `aip audit` and `aip export runs` print the list on stderr, the SDK gives it
as `covered`, and the console shows it under the query. The scope is worked out per request from
the pass and the names in the store (`scope` in `src/aip/server/app.py`); the queries over runs
share one filter on a run's name and the queries over revisions one list of bundles, and both
take the list of names (`src/aip/server/audit.py`).

**A question of your own.** Every audit query runs in a transaction that is never committed
(Neo4j's read transaction, a rolled-back one on Relate), and the built-ins are the only ones: the
server keeps no query of anyone's. Up to 0.9 it did (`PUT /audit/{name}`), and such a query could
read the whole database, whoever ran it and whichever procedure they were meant to see, so it was
removed in 0.10 ([`upgrading.md`](upgrading.md)). Someone with a question the built-ins do not
answer runs `aip export runs` and queries the file, or queries the database itself with its
operator's leave ([`deploying.md`](deploying.md) has how Neo4j Browser or a driver reaches the
store). A node of the old label a store still holds is left alone and never read.

**Export.** `GET /export/runs` writes the runs that match, the graph of every bundle among them
and those bundles' revisions into a new Relate file with the statements the store itself uses,
so the file is a small store: every query of `docs/language/queries.md` answers on it as it
does here, with no server. `since` is a date or a timestamp a run started at or after.

## 5. Configuration

`aip server --init` writes `~/.config/aip/server.toml` with every setting commented;
`--example-config` prints it. Precedence: flags, the environment (a `.env` is loaded into it
without overriding), the file, defaults (`src/aip/server/config.py`). `[server]` is the listener
(`host`, `port`, `token`, `read_token`, `localhost_open`, `log_level`, `allow_origins`),
`[tokens]` names people, `[access]` names an identity provider in place of the tokens (`issuer`,
`audience`, `client_id`, `roles_claim`, and the table `[access.roles]`, a provider's role names
onto AIP's; section 2), `[backend]` picks the store (`kind = "relate"` with `path`, or `"neo4j"`
with `uri`, `user`, `password`, `database`). A file with both `issuer` and a token is refused
with one sentence saying to choose one. A file that still says `kind = "filesystem"` is
refused with where the store is now; keys an older `aip` wrote that change nothing
(`server.inspector`, `backend.root`, `backend.cache_dir`) are ignored with a warning.

## 6. The local server

`aip config server local` (what the installer sets) points a client at a server on its own
machine that nobody starts by hand (`src/aip/client/local.py`). The first request that finds
nothing answering starts `aip server --local` as a process of its own and is sent again; every
later command reuses it; it stops when no request has arrived for 15 minutes, and the next
command starts it again. Nothing is lost in between: the store is the Relate file `aip server`
opens by default.

| | Default | Moved by |
|---|---|---|
| address | `http://127.0.0.1:8247` | `AIP_LOCAL_PORT` |
| store and log | `~/.local/share/aip/server/store.rl`, `local.log` beside it | `AIP_LOCAL_DATA` (the directory) |
| idle before it stops | 900 seconds | `AIP_LOCAL_IDLE` (0: never) |

`--local` means loopback only, the Relate backend, no token, and no config file or `.env` read,
so it is the same server whichever directory the client stood in. The port is not 8000, where
`aip server` listens by default, so a server started by hand and the local one do not collide;
they do share the default store file, which one process holds at a time: started with no
`--path`, `aip server` opens the file the local server opens, so it shows the same catalog and
the same runs, and whichever of the two starts second is refused with a sentence that names the
file and says another process holds it. `aip config` says which file or database the configured
server is on (`store:`, from the server's `GET /health`; for the local server when it is not
running, the file it will open, and nothing is started to say so). A client tells its
server from anything else on the port by `GET /health`, and reports what it found when it is not
one. A run never fails because of this: when the local server cannot be started (a broken
install, the port is taken, another process holds the store), the stop is
reported as not recorded with the reason, and the last line of the log. `aip server --local
--stop` stops it by hand, which an upgrade needs: a running server keeps the code it started
with. A remote server is `aip config server URL --token T`; the token's name on the server is
the `user` of the runs.

## 7. Around the server

`aip mcp` (`docs/mcp.md`) is the client as an MCP server: it records runs here as any client
does, and with `aip config server local` its first call starts the local server the same way.
The console (`console/`, plan C1)
is on this API: it reads the catalog, the graph of a revision or a draft, the runs and the audit
queries from the page, and runs procedures through the `aip` CLI on its own machine.

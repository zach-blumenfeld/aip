# Where the catalog and the runs live

Every run happens on the machine that starts it. What `aip server` keeps is the catalog of
published procedures and the record of every run, in one graph. This page is the three ways to
set that up, in the order most people meet them: on your own machine, on your own machine with
Neo4j Browser looking in, and shared across teams.

| | Who starts what | Good for |
|---|---|---|
| [On your machine](#on-your-machine) | nothing: `aip` starts a server when it needs one | one person, a laptop, CI |
| [Explore the data with Cypher](#explore-the-data-with-cypher) | `relate serve`, then `aip server` | looking at the procedures and runs as a graph, in Neo4j Browser or from a driver |
| [Share Across Teams](#share-across-teams) | a Neo4j database, usually Aura, and one or more `aip server`s | one catalog and one record for many people |

The design behind all three is [`server-design.md`](server-design.md).

## On your machine

This is what the installer sets up, and there is nothing to run:

```bash
aip config server local      # the installer has done this already
aip list                     # the first command that needs a server starts one
```

The server listens on `http://127.0.0.1:8247`, stops when it has been idle for fifteen minutes,
and the next command starts it again. Its store is one file,
`~/.local/share/aip/server/store.rl`, kept by [Relate](https://relatedb.ai), an embedded graph
database that is installed with `aip`. `aip server --local --stop` stops it now.

**The server is the only program that can open that file while it runs.** Nothing else can read
it, not even read-only. To look at the runs you have `aip runs`, `aip audit` and the console
(`npx aip-console --server http://127.0.0.1:8247`). To look at them in Neo4j Browser, or from
any Bolt driver, use the next section.

## Explore the data with Cypher

The catalog and the runs are a graph, and Cypher is the way to ask it anything the built-in
audit queries do not. To have Neo4j Browser and the server on the same store at once, Relate
serves the file over Bolt and the server becomes one of its clients, as Browser is. It is the
same store file before and after, so nothing is copied or converted.

**1. Install the `relate` command.** It is a separate program from the `relate-db` library that
`aip` installs.

```bash
curl -sSfL https://relatedb.ai/install.sh | bash
relate --version
```

On Windows, download `relate-windows-amd64.exe` from the
[Relate releases](https://github.com/relatedb/relate/releases).

**2. Stop the server that has the file open.**

```bash
aip server --local --stop        # the on-demand local server; Ctrl-C a server you started yourself
```

**3. Serve the store over Bolt.** Pick a password; it is the one Browser and the server both use.

```bash
relate serve --database ~/.local/share/aip/server/store.rl --bolt 7687 --auth neo4j:<password>
```

Leave it running. It listens on this machine only (`127.0.0.1`).

**4. Start the server against it,** in a second terminal, and point the client at that server.

```bash
export NEO4J_PASSWORD=<password>
aip server --backend neo4j --uri bolt://127.0.0.1:7687 --user neo4j     # http://127.0.0.1:8000
aip config server http://127.0.0.1:8000                                 # a third terminal
aip list                                                                # the same catalog as before
```

The backend is called `neo4j` because Bolt is the protocol Neo4j speaks; the store is still your
Relate file. `GET /health` says `"backend": "neo4j"` for the same reason.

**5. Open Neo4j Browser.** Go to [browser.neo4j.io](https://browser.neo4j.io), choose
`neo4j://`, enter `127.0.0.1:7687`, user `neo4j` and your password. Any Bolt driver connects
the same way, to `bolt://127.0.0.1:7687`.

Then ask. Every procedure the store holds, with its steps:

```cypher
MATCH (p:Procedure)-[:HAS_STEP]->(s:Step)
RETURN p, s
```

[`language/queries.md`](language/queries.md) has the queries worth knowing: the control flow of
a procedure, where a key comes from, the runs of a procedure step by step, which routes fired
their confidence check. [`language/bundle.md`](language/bundle.md) is the schema.

**Whoever connects over Bolt can write as well as read.** There is one password and no
read-only user, so treat the address as the database itself and do not change the graph by
hand: the record is what an audit reads.

**To go back** to the server that needs nothing: stop both programs, then

```bash
aip config server local
```

Everything published or recorded in between is in the file, and the local server serves it.

What was checked: steps 2 to 4 and the way back were run on 2026-11-17 on one store with a
procedure published first (`relate` 1.0.1, `relate-db` 1.1.0), and the server's whole test suite
passes against a store served this way. A driver was connected over Bolt, and a wrong password
was refused. Step 5, the hosted Browser, follows Relate's own guide
([Connect Neo4j Browser](https://relatedb.ai/docs/guides/serve/bolt.md)) and was not run here.

## Share Across Teams

For one catalog and one record that many people use, the store is a database that everyone's
server can reach. `aip server` connects over Bolt to any Neo4j database, or to a Relate instance
served as above. The easiest to host is [Neo4j Aura](https://console.neo4j.io), because it is
fully managed: no machine to run, backups included.

**1. Create the database.** In the [Aura console](https://console.neo4j.io), create an instance
and download its credentials file when it is offered: the password is shown once. You need three
values from it: the URI (`neo4j+s://xxxxxxxx.databases.neo4j.io`), the user (`neo4j`) and the
password.

**2. Connect a server to it.**

```bash
export NEO4J_PASSWORD=<password>
aip server --backend neo4j --uri neo4j+s://xxxxxxxx.databases.neo4j.io --user neo4j
aip config server http://127.0.0.1:8000
aip list        # the four procedures aip ships, published on the store's first start
```

To keep the settings instead of typing them, `aip server --init` writes
`~/.config/aip/server.toml` with every setting commented; set `kind = "neo4j"`, `uri` and `user`
under `[backend]`, and keep the password in the environment or in a `.env` file beside where you
start the server.

In this arrangement the server is still on your machine and only the database is remote.
Everyone who does the same sees the same catalog and the same runs, and Neo4j Browser or Aura's
Query tab opens the same graph with no extra step.

### One server for everyone

Each person running their own server is the quick way, and it has costs: every laptop holds the
database password, which can change anything, and the record cannot say who made a run, because
a server on your own machine asks for no token. For a team that needs either, run one
`aip server` that everyone points at:

```bash
aip server --backend neo4j --uri neo4j+s://xxxxxxxx.databases.neo4j.io --user neo4j \
           --host 0.0.0.0 --no-localhost          # on a machine everyone can reach; tokens below
```

with the people named in its config file (`aip server --init`):

```toml
[tokens]            # one bearer token per person; the name is the `user` on their runs
zach = "..."
priya = "..."

[server]
read_token = "..."  # a token that can read and nothing else: the console for an auditor
```

and each person, once:

```bash
aip config server https://aip.example.com --token <their token>
```

What that buys:

- **The database password is in one place.** Clients hold a token for the server, not for the
  database.
- **The record says who.** Every run is recorded with the name of the token that made it; `aip
  runs --user zach` and the audit queries filter on it.
- **One console.** `npx aip-console --server https://aip.example.com`, with a token, shows the
  whole team's catalog and history; or host the console once, read-only, at an address everyone
  opens ([below](#a-hosted-read-only-console)).
- **One place to upgrade.**

What to know before relying on it:

- **A named token can do everything** ([above](#tokens-and-what-each-can-do)), publishing
  included, and publishing decides what code other people's clients run.
- **`aip server` serves plain HTTP.** Put it behind something that terminates TLS (a reverse
  proxy, a load balancer) before it leaves a private network, and keep `--host` on `127.0.0.1`
  until a token is set.
- **The server runs no procedure.** Runs still happen on each person's machine, with their
  files, their decision-model key and their credentials; the server is where they are published
  and recorded.

### A hosted, read-only console

`npx aip-console` starts the console on your own machine, because it runs procedures there with
your `aip`. For people who only look (the catalog, a procedure and its graph, its source and
diffs, history, a run's record, run traffic, the audit queries), the same page can be hosted
once, as static files on any web server, at an address the team shares. Hosted, it reads and
nothing more: Run and the Studio are not offered, and the page says they need `aip-console` on
your own machine.

**1. Write the files.** On any machine with Node:

```bash
npx aip-console --static ./aip-console-site --server https://aip.example.com
```

That writes the built page into `./aip-console-site` with one file beside `index.html` that
names the server, `console.json`:

```json
{
  "server": "https://aip.example.com"
}
```

The page reads it when it opens, so pointing the console at another server is an edit to that
file, not a new build. `server` is the AIP server's address as a browser reaches it; a path on
the page's own host (`"/api"`); or `""`, the page's own address, for the reverse proxy of step 2.
The folder needs no `aip` and no process of its own: copy it to whatever serves your static
files, under any path.

**2. Let the page call the server.** The page calls the AIP server from the browser, so one of
two things has to hold.

- **The page is at another address than the server.** Name the page's origin (scheme, host and
  port, no path) in the server's config, and the server answers its calls; a page anywhere else
  on the web cannot read it:

  ```toml
  [server]
  allow_origins = ["https://console.example.com"]
  ```

  (`aip server --allow-origin https://console.example.com` is the flag.)

- **One address serves both**, behind the reverse proxy that already terminates TLS for the
  server. Nothing to configure on the server then, since the page and the server share an
  origin. Write the files with no `--server` (`console.json` then holds `"server": ""`), serve
  them under a path of their own and send everything else to `aip server`. With Caddy:

  ```
  aip.example.com {
      redir /console /console/
      handle_path /console/* {
          root * /srv/aip-console-site
          file_server
      }
      reverse_proxy 127.0.0.1:8000
  }
  ```

  The console is then `https://aip.example.com/console/`, and `aip config server
  https://aip.example.com` is unchanged for the clients.

**3. Sign in.** What the page opens on follows the server:

| The server | What the page does |
|---|---|
| has tokens | opens on a sign-in screen that asks for one. A token the server accepts opens the catalog, and the header says whose it is and what it allows ("read only" for the read-only token); one it refuses stays on the screen with the server's reason. The browser keeps the token until you sign out, so a new tab does not ask again |
| is open | opens on the catalog: there is nothing to sign in to |
| uses an identity provider | opens on a sign-in screen with one button, which takes you to the identity provider and brings you back to the page you asked for, signed in. The header says who you are and your AIP roles. What to set up for it is [below](#signing-in-to-the-hosted-console-through-an-identity-provider) |

Give the people who only look the read-only token. The page is as trusted as the address it is
served from: the browser keeps the token for that origin, where any script the origin serves can
read it, so host the page over HTTPS on a host you control, and do not share that origin with
pages you do not trust. The server needs to be 0.10.0 or newer: the page asks it whose token
it holds (`GET /whoami`).

What was checked: the console's test suite builds the static folder with `--static`, serves it
with a plain web server under a path of its own on another origin than the server, and opens
every read page and the sign-in screen against a server with tokens and an open one. Against a
server with an identity provider it signs in through the sign-in page of the suite's stand-in
provider, opens every read page, signs out, lets a pass run out and be renewed, and refuses a
sign-in. No real identity provider has been tried with the hosted page yet, and the Caddy
configuration above was not run for this page.

#### Signing in to the hosted console through an identity provider

On a server with `[access]`, the hosted page signs people in the way a web application does:
the browser goes to the identity provider, the person signs in there, and the provider sends
the browser back with a code that the page exchanges for a pass (the authorization-code flow
with PKCE). The page holds no secret, and uses the application the server already names
(`client_id` under `[access]`, else the audience), the one `aip login` signs in to. Three things
have to be in place.

**At the identity provider**, on that application:

| What | The value |
|---|---|
| Kind of application | A public client (a single-page application): no client secret, the authorization-code flow with PKCE (`S256`). `aip login` needs the same application to allow the device flow, so one application serves both |
| Redirect address | The console's address exactly as people open it, ending in `/`, with no `index.html` and nothing after: `https://console.example.com/`, or `https://aip.example.com/console/` behind the reverse proxy above. The page sends that address and no other, whichever of its pages was asked for |
| Post-logout redirect address | The same address. Signing out sends the browser to the provider to end its session there, and the provider sends it back here |
| Allowed web origins (CORS) | The console's origin (scheme, host and port, no path): `https://console.example.com`. The page calls the provider's discovery document and its token endpoint from the browser |
| Scopes | `openid profile email offline_access`, the ones `aip login` asks for. `offline_access` is what lets the page renew a pass; without it the person signs in again when the pass runs out |

**At the AIP server**, the page's origin in `allow_origins`, as in step 2, unless one address
serves both.

**The page itself** has to be served over HTTPS (or from `localhost`): a browser gives a page on
plain HTTP no way to compute the challenge the flow needs, and the page says so in place of
signing in.

What the page does with the sign-in:

- **It keeps the pass for the tab.** The pass, the token that renews it and the id token are in
  the tab's session storage: a reload stays signed in, closing the tab forgets them, and
  nothing is written anywhere that outlives the tab. A new tab opens on the sign-in screen;
  its button comes straight back signed in while the identity provider still knows you, with no
  password asked.
- **It renews the pass** shortly before it runs out, and when the server answers that it has,
  with the renewal token, and the person notices nothing. When the provider no longer renews
  it (an administrator signed the person out, or the renewal token ran out), the page goes back
  to the sign-in screen and says so.
- **"Sign out" forgets all three and ends the session at the identity provider**, when its
  discovery document names an `end_session_endpoint`: otherwise the next person at that browser
  would be signed back in as you by pressing the button. This signs you out of the identity
  provider in that browser, so other applications that use it ask again too. A provider with no
  such endpoint is left alone, and the tab only forgets.
- **A sign-in that fails says why** on the sign-in screen: the provider refused it, or what came
  back was not the answer to the sign-in this tab started (its `state` differs), in which case
  the code is not used.

A role taken away shows at the next renewal, as everywhere else. The same trust applies as with a
token: a script served from the page's origin can read what the tab keeps.

### Tokens and what each can do

A client proves who it is with a bearer token (`aip config server URL --token T`, or `AIP_TOKEN`;
the console on your machine takes one on its server page, a hosted one on its sign-in screen). The server knows three kinds:

| Token | Where it is set | What it can do | How its runs are recorded |
|---|---|---|---|
| A named token, one per person | `[tokens]` in the config file: `zach = "..."` | everything below | `user` is the name |
| The shared token | `aip server --token T`, or `token` under `[server]` | everything below | no `user` |
| The read-only token | `aip server --read-token T`, or `read_token` under `[server]` | read only | it records nothing |

And three permissions, which the server calls scopes:

| Scope | What it allows | The commands that need it |
|---|---|---|
| `read` | see the catalog, a procedure, the runs and the audit queries | `aip list`, `search`, `info`, `get`, `pull`, `runs`, `audit`; every page of the console |
| `run` | record a run, and upload the draft a run of a folder is recorded against | `aip run`, `aip resume`, `aip agent` (the run itself is local; this is the recording) |
| `publish` | publish, pin and retire a revision | `aip publish`, `pin`, `retire`, `upgrade` |

Three rules go with them:

- **With no token configured, the server is open**: anyone who can reach it can do everything,
  and no run has a `user`. Set at least one token before the server listens anywhere but
  `127.0.0.1`.
- **A client on the server's own machine needs no token**, even when tokens are set, unless the
  server was started with `--no-localhost` (or `localhost_open = false`).
- **There is nothing between "everything" and "read only" today.** A named token cannot be
  limited to recording runs without publishing; the scopes exist in the server and the config
  file does not yet offer them one by one.

The reference is [`server-design.md`](server-design.md), section 2 ("Auth" and "Identity"), and
`aip server --example-config` prints every setting.

What was checked: a server on the Neo4j backend was started, listed and published to on
2026-11-17 against a local Neo4j, and the server's test suite runs over Neo4j as well as Relate.
An Aura instance, a server on a remote machine, and the console pointed at one were not run for
this page; that is [#31](https://github.com/zach-blumenfeld/aip/issues/31).

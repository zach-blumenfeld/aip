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

**3. Serve the store over Bolt.** The user and the password are yours to choose here, in
`--auth <user>:<password>`: nothing issues them. The user is `neo4j` below; pick a password, and
it is the one Browser and the server both use.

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
and download its credentials file when it is offered: Aura makes the user and the password, and
shows the password only then. The file is a few lines of text, named
`Neo4j-xxxxxxxx-Created-<date>.txt`, and holds the three values you need:

```
NEO4J_URI=neo4j+s://xxxxxxxx.databases.neo4j.io
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=<password>
```

**2. Connect a server to it.** The file's names are the ones `aip server` reads, so the file can
be handed over as it is:

```bash
aip server --backend neo4j --env-file Neo4j-xxxxxxxx-Created-<date>.txt
aip config server http://127.0.0.1:8000
aip list        # the four procedures aip ships, published on the store's first start
```

Or give the three values yourself:

```bash
export NEO4J_PASSWORD=<password>
aip server --backend neo4j --uri neo4j+s://xxxxxxxx.databases.neo4j.io --user neo4j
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

- **A named token can do everything** ([below](#tokens-and-what-each-can-do)), publishing
  included, and publishing decides what code other people's clients run. To say who may run,
  publish and audit each procedure, the server takes its callers from an identity provider in
  place of tokens ([below](#an-identity-provider-and-its-roles)): people then sign in with
  `aip login`, and a run carries the name they signed in with.
- **`aip server` serves plain HTTP.** Put it behind something that terminates TLS (a reverse
  proxy, a load balancer) before it leaves a private network, and keep `--host` on `127.0.0.1`
  until a token or an identity provider is set.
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
sign-in. Against a real identity provider, the page was tried once, with Keycloak, on
2026-12-23 (the [walk-through](#a-walk-through-keycloak-in-docker) says how, and what Keycloak
wants); no other provider has been tried with it, and the Caddy configuration above was not
run for this page.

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
| Kind of application | A public client (a single-page application): no client secret, the authorization-code flow with PKCE (`S256`). `aip login` needs the same application to allow the device flow, so one application serves both. Where the provider can *require* PKCE of an application, check that this leaves the device flow alone: Keycloak then requires it of the device flow too, which `aip login` does not send, so there the setting stays off, and the page sends its challenge all the same |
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
  such endpoint is left alone, and the tab only forgets. The renewal token is forgotten, not
  taken back: Keycloak, for one, goes on honouring a renewal token asked for with
  `offline_access` after the session has ended, until an administrator signs the person out of
  every session or the token has gone unused for as long as the realm allows.
- **A sign-in that fails says why** on the sign-in screen: the provider refused it, or what came
  back was not the answer to the sign-in this tab started (its `state` differs), in which case
  the code is not used.

A role taken away shows at the next renewal, as everywhere else. The same trust applies as with a
token: a script served from the page's origin can read what the tab keeps.

### Who may do what: open, tokens, or an identity provider

A server is in one of three states, and its config file decides which:

| State | How it is set | Who may do what |
|---|---|---|
| Open | no token and no `[access]` in the config. The default, and what your own machine uses | anyone who can reach it can do everything, and no run has a `user` |
| [Tokens](#tokens-and-what-each-can-do) | `token`, `read_token` or `[tokens]` | a named token or the shared token: everything. The read-only token: read |
| [An identity provider](#an-identity-provider-and-its-roles) | `[access]` with `issuer` | what the roles in the caller's pass allow, procedure by procedure |

A server uses tokens or an identity provider, never both: a config that holds both is refused
at start. Set one of them before the server listens anywhere but `127.0.0.1`. Tokens are the
quick way and stay as coarse as they are: anything between "everything" and "read only", such
as who may run or audit which procedure, needs an identity provider.

#### Tokens and what each can do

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

Two rules go with them:

- **A client on the server's own machine needs no token**, even when tokens are set, unless the
  server was started with `--no-localhost` (or `localhost_open = false`).
- **There is nothing between "everything" and "read only".** A named token cannot be limited to
  recording runs without publishing, or to some procedures and not others. That is what an
  identity provider is for.

#### An identity provider and its roles

An identity provider is a separate system that holds the users, their groups and their roles,
signs people in, and signs a short-lived *pass* (a JWT) for each caller. Keycloak and authentik
are open source; Entra and Okta are the common commercial ones; anything that speaks OpenID
Connect should do. The server is told where it is:

```toml
[access]
issuer = "https://id.example.com/realms/acme"   # the provider's address, as its passes name it
audience = "aip"                                # what a pass must be issued for
# client_id = "aip"                             # the application `aip login` signs in as; the audience unless set
# roles_claim = "roles"                         # where the pass holds the roles, a dotted path
```

From then on every call but `GET /health` carries a pass, a caller on the server's own machine
included. The server checks the pass's signature with the provider's public keys, its issuer,
its audience and its expiry, and reads who is calling and their roles from it. It keeps no
users, groups, roles or passes of its own, and has no administrator: whoever administers the
identity provider decides who may do what, there, and the provider's own log is the record of
those changes. Three kinds of role count, by name:

| Role in the pass | What it allows |
|---|---|
| `aip:publish` | publish, pin and retire any procedure, and see every procedure. Not runs |
| `aip:run:<name or pattern>` | find and fetch the procedures it covers, record runs of them, and see one's own runs |
| `aip:audit:<name or pattern>` | read the procedures it covers and every run of them, whoever ran it. It cannot record a run |

A pattern uses `*` for any run of characters: `aip:run:lending_*` covers every procedure whose
name starts with `lending_`, and `aip:run:*` covers all. So a group of procedures is a shared
prefix, and whoever publishes a procedure decides who can run and audit it by what they name
it. The roles add up and nothing takes one away. Someone signed in with no AIP role can do
nothing, with one exception: everyone signed in may run the four procedures `aip` ships
(`make_procedure`, `build_procedure`, `edit_procedure`, `assist`), since `aip agent` needs
`assist`. A refused call says which role it needs and on which procedure.

What to set up at the provider, whichever it is:

| What | Why |
|---|---|
| An application for AIP, a public client (no secret) that allows the device flow | `aip login` signs people in with it: the client prints an address and a code, and the person signs in on any browser. The server hands its name to clients in `GET /health` |
| The application's name in the `aud` of its passes | the server refuses a pass issued for anything but `audience` |
| The scopes `openid profile email offline_access` | what `aip login` and the hosted console ask for, and they ask for nothing else. `offline_access` is what gets a token to renew the pass with |
| The roles in the pass | under `roles` unless `roles_claim` names another field. A provider whose role names cannot hold `:` or `*` keeps names of its own, and `[access.roles]` maps them: `"aip-run-lending" = "aip:run:lending_*"` |
| The roles given to groups, or to people | a role held by a group reaches every member's pass |
| A service account for each program with no person behind it, an id and a secret | the client sends both to the provider's token endpoint, in the form's body, when `AIP_CLIENT_ID` and `AIP_CLIENT_SECRET` are set (the client-credentials exchange) |
| For the hosted console, its address | [above](#signing-in-to-the-hosted-console-through-an-identity-provider) |

What to know before relying on it:

- **A run's `user` is the name in the pass**: its `preferred_username`, else its `email`, else
  its `sub`. The `sub`, which stays the same when someone is renamed, is kept beside it as
  `user_id`. A service account's runs carry the name the provider gives the account.
- **A role given or taken away counts from the caller's next pass**, not at once. A pass lives
  for minutes (five on Keycloak unless changed) and the client renews it by itself, so that is
  how long a removed role keeps working. Nothing needs a restart, of the server or of anyone's
  client.
- **`aip logout` and the console's "sign out" forget the pass and its renewal token; they do
  not take them back.** A provider may go on honouring a renewal token that was copied
  elsewhere first. To cut someone off, sign them out at the provider, which is also where a
  lost laptop is dealt with.
- **The server decides who fetches a procedure, whose runs it records and who reads them.** A
  run happens on the caller's machine, so it cannot stop someone running a bundle file they
  already hold; such a run is not recorded.
- **Publishing is all or nothing.** `aip:publish` covers every procedure, and with it every
  name, which is what run and audit roles are matched against.

The reference is [`server-design.md`](server-design.md), section 2 ("Auth" and "Identity"), and
`aip server --example-config` prints every setting.

### A walk-through: Keycloak in Docker

This sets up all of the above on one machine with [Keycloak](https://www.keycloak.org), an
open-source identity provider, in Docker: the application, the three kinds of role, a group, two
people and a service account, then a server that uses them, and what each of them is then
allowed and refused. It needs Docker and `aip` 0.10.0 or newer, and leaves what you have alone:
the server here keeps its config and its store in a folder of its own, on a port of its own.
The passwords are a demo's, for a Keycloak that listens on this machine only.

The commands use `kcadm.sh`, Keycloak's admin command, inside the container. Each step also
says where the same thing is in the admin console, `http://localhost:8080/admin` (user `admin`,
password `admin`). Use `localhost` throughout for Keycloak, never `127.0.0.1`: Keycloak writes
the address it was called at into each pass, and the server compares it with `issuer` letter
for letter.

**1. Start Keycloak and make a realm.** A realm is Keycloak's word for one set of users and
applications; its address is the issuer.

```bash
docker run -d --name aip-keycloak -p 127.0.0.1:8080:8080 \
  -e KC_BOOTSTRAP_ADMIN_USERNAME=admin -e KC_BOOTSTRAP_ADMIN_PASSWORD=admin \
  quay.io/keycloak/keycloak:26.8.4 start-dev
```

Give it a few seconds, until `docker logs aip-keycloak` ends with a line that says `Listening
on`. Then, in the terminal the rest of the Keycloak commands will use:

```bash
kc() { docker exec -i aip-keycloak /opt/keycloak/bin/kcadm.sh "$@"; }
kc config credentials --server http://localhost:8080 --realm master --user admin --password admin
kc create realms -s realm=acme -s enabled=true
kc update events/config -r acme -s adminEventsEnabled=true -s adminEventsDetailsEnabled=true
```

The last line has Keycloak keep a record of every change an administrator makes, which it does
not do unless asked. In the admin console: the realm list at the top left, "Create realm"; then
"Realm settings", "Events", "Admin events settings".

**2. The application.** One application serves both `aip login` and the hosted console: a
public client with the device flow for the first and the browser's sign-in (the "standard
flow") for the second.

```bash
kc create clients -r acme -f - <<'JSON'
{
  "clientId": "aip",
  "name": "AIP",
  "publicClient": true,
  "standardFlowEnabled": true,
  "directAccessGrantsEnabled": false,
  "redirectUris": ["http://localhost:8300/"],
  "webOrigins": ["http://localhost:8300"],
  "attributes": {
    "oauth2.device.authorization.grant.enabled": "true",
    "post.logout.redirect.uris": "http://localhost:8300/"
  }
}
JSON
AIP=$(kc get clients -r acme -q clientId=aip --fields id --format csv --noquotes)

kc create clients/$AIP/protocol-mappers/models -r acme -f - <<'JSON'
{
  "name": "aip-audience",
  "protocol": "openid-connect",
  "protocolMapper": "oidc-audience-mapper",
  "config": {"included.client.audience": "aip", "access.token.claim": "true", "id.token.claim": "false"}
}
JSON
```

Three things here are Keycloak's own:

- **The second command is the audience.** Keycloak does not put an application's own name in
  the `aud` of the passes it issues to it, so without this mapper the server refuses every
  person's pass: `the pass was issued for another application, not for 'aip'`.
- **Leave the PKCE method unset.** The hosted console sends its PKCE challenge whether or not
  Keycloak requires one. Set to `S256` (the client's "Advanced" tab, "Proof Key for Code Exchange Code
  Challenge Method"), Keycloak demands one of the device flow as well, and `aip login`, which
  sends none, is refused with `Missing parameter: code_challenge_method`.
- **`offline_access` needs nothing.** A new Keycloak client may ask for it, and a new user may
  be given it.

The three addresses are the hosted console's, for step 9, and do nothing until then. In the
admin console: "Clients", "Create client", with "Client authentication" off and "Standard flow"
and "OAuth 2.0 Device Authorization Grant" on; the addresses are "Valid redirect URIs", "Valid
post logout redirect URIs" and "Web origins"; the mapper is under the client's "Client scopes"
tab, `aip-dedicated`, "Add mapper", "By configuration", "Audience".

**3. The three kinds of role**, as roles of the application.

```bash
kc create clients/$AIP/roles -r acme -s name=aip:publish
kc create clients/$AIP/roles -r acme -s 'name=aip:run:lending_*'
kc create clients/$AIP/roles -r acme -s 'name=aip:audit:lending_*'
```

Keycloak takes `:` and `*` in a role's name as they are, so there is no `[access.roles]` map to
write. A role of an application (a "client role": "Clients", `aip`, "Roles") is in the pass
under `resource_access.aip.roles`, which is what the server's `roles_claim` will say in step 6.
A role of the realm ("Realm roles") would be under `realm_access.roles`.

**4. A group that holds a role, and two people.** Ravi is in the group, and so may run the
lending procedures. Mei is given the audit role directly.

```bash
kc create groups -r acme -s name=lending
kc add-roles -r acme --gname lending --cclientid aip --rolename 'aip:run:lending_*'

kc create users -r acme -s username=ravi -s enabled=true -s email=ravi@example.com -s firstName=Ravi -s lastName=Example
kc set-password -r acme --username ravi --new-password ravi-demo
RAVI=$(kc get users -r acme -q username=ravi --fields id --format csv --noquotes)
LENDING=$(kc get groups -r acme -q search=lending --fields id --format csv --noquotes)
kc update users/$RAVI/groups/$LENDING -r acme -n

kc create users -r acme -s username=mei -s enabled=true -s email=mei@example.com -s firstName=Mei -s lastName=Example
kc set-password -r acme --username mei --new-password mei-demo
kc add-roles -r acme --uusername mei --cclientid aip --rolename 'aip:audit:lending_*'
```

In the admin console: "Groups", "Create group", then the group's "Role mapping", "Assign role",
filtered by clients; "Users", "Add user", then the user's "Credentials", "Groups" and "Role
mapping" tabs.

**5. A service account**, for the program that publishes. In Keycloak that is a second client,
one with a secret, whose "service account" is a user named `service-account-<client>`.

```bash
kc create clients -r acme -s clientId=aip-ci -s publicClient=false -s serviceAccountsEnabled=true -s standardFlowEnabled=false
kc add-roles -r acme --uusername service-account-aip-ci --cclientid aip --rolename aip:publish
CI=$(kc get clients -r acme -q clientId=aip-ci --fields id --format csv --noquotes)
```

It needs no audience mapper: Keycloak names in a pass's `aud` every other application whose
roles the pass carries, and this one carries a role of `aip`. In the admin console: "Clients",
"Create client", with "Client authentication" on and only "Service accounts roles" ticked; the
secret is on its "Credentials" tab and the role on its "Service accounts roles" tab.

**6. The server.** In a folder of its own, so that nothing of yours is touched:

```bash
mkdir aip-access-demo && cd aip-access-demo
cat > aip-server.toml <<'EOF'
[server]
port = 8250

[access]
issuer = "http://localhost:8080/realms/acme"
audience = "aip"
roles_claim = "resource_access.aip.roles"

[backend]
path = "store.rl"
EOF
```

Start it from that folder in a second terminal, and leave it running. It reads the
`aip-server.toml` of the folder it is started in:

```bash
cd aip-access-demo && aip server
```

**7. Publish as the service account, then sign in and run as a person.** Back in the first
terminal, two procedures to try it with, the same but for their names:

```bash
for name in lending_loan_review hr_onboarding; do
  mkdir -p procedures/$name
  cat > procedures/$name/procedure.aip <<EOF
Procedure $name
  "A procedure to try access control with: one step, which is the agent's."

Start "A note for the agent." {
  note: string
  Next_Step reply
}

Task_Agent reply "Answer the note in one line." {
  Read note
  Produce answer: string
  Next_Step end
}

End "The agent's answer." {
  Read answer
}
EOF
done

aip config server http://127.0.0.1:8250
aip list
```

`aip config server` prints the settings, and the list is refused, since nobody is signed in:

```text
aip: missing_token: this server uses an identity provider; run `aip login`
```

The service account publishes both. Its id and its secret go in the environment, and nothing
is written to disk:

```bash
export AIP_CLIENT_ID=aip-ci
export AIP_CLIENT_SECRET=$(kc get clients/$CI/client-secret -r acme --fields value --format csv --noquotes)
aip publish procedures/lending_loan_review
aip publish procedures/hr_onboarding
aip run lending_loan_review -i '{"note": "hello"}' > /dev/null
unset AIP_CLIENT_ID AIP_CLIENT_SECRET
```

```text
lending_loan_review@1  bundle c0e910d65cf8
hr_onboarding@1  bundle 750668aee895
aip: not recorded: forbidden: service-account-aip-ci may not record a run of the procedure 'lending_loan_review': that needs the role `aip:run:lending_loan_review` (or one whose pattern covers that name, such as `aip:run:lending_*`); the next stop will try again
```

Publishing is all its role allows: the run happened, on this machine, and the server would not
record it. Now a person. `aip login` prints an address and a code; open the address in a
browser, sign in as `ravi` with the password `ravi-demo`, and press "Yes" when Keycloak asks
whether to grant AIP access:

```bash
aip login
aip list
aip run lending_loan_review -i '{"note": "hello"}' > /dev/null
aip runs
aip run hr_onboarding -i '{"note": "hello"}'
```

```text
to sign in to http://127.0.0.1:8250, open http://localhost:8080/realms/acme/device in any browser and enter the code NTFB-QBJW
(or open http://localhost:8080/realms/acme/device?user_code=NTFB-QBJW, which carries the code)
waiting for http://localhost:8080/realms/acme ...
signed in to http://127.0.0.1:8250 as ravi
assist               @1  1 revision(s)  Do a task with the catalog's procedures; ...
build_procedure      @1  1 revision(s)  Build an AIP procedure from a brief and a folder of documents: ...
edit_procedure       @1  1 revision(s)  Change an AIP procedure as an instruction says: ...
lending_loan_review  @1  1 revision(s)  A procedure to try access control with: one step, which is the agent's.
make_procedure       @1  1 revision(s)  Build an AIP procedure from a description: ...
RUN               NAME                   STATUS  AGENT  STARTED                        UPDATED
433720dd1aae4070  lending_loan_review@1  paused  cli    2026-12-24T04:44:32.419+00:00  2026-12-24T04:44:32.420+00:00
{
  "error": "invalid_input",
  "step": null,
  "message": "forbidden: ravi may not see the procedure 'hr_onboarding': that needs the role `aip:run:hr_onboarding` or `aip:audit:hr_onboarding` (or one whose pattern covers that name, such as `aip:run:hr_*`), or `aip:publish`",
  "kind": "forbidden",
  "run_id": null,
  "resumable": false
}
```

Ravi sees the lending procedure and the four that ship, and not `hr_onboarding`. The run is
recorded under Ravi's name: `aip runs --json` shows `"user": "ravi"` and, beside it, `user_id`,
Keycloak's id for that user. The procedure outside the group's role is refused, with the roles
that would allow it. (A list's descriptions are cut short here, at `...`.)

**8. Take the role away, and sign in as the auditor.** Ravi leaves the group:

```bash
kc delete users/$RAVI/groups/$LENDING -r acme
aip list
```

The list is unchanged, because the pass Ravi holds still says what it said. A Keycloak pass
lives five minutes ("Realm settings", "Tokens", "Access Token Lifespan"); after that the client
renews it, with nothing for Ravi to do, and the new one has no role. So wait five minutes:

```bash
sleep 300
aip list
aip info lending_loan_review
kc get admin-events -r acme -q resourceTypes=GROUP_MEMBERSHIP --fields operationType,resourcePath
```

```text
assist           @1  1 revision(s)  Do a task with the catalog's procedures; ...
build_procedure  @1  1 revision(s)  Build an AIP procedure from a brief and a folder of documents: ...
edit_procedure   @1  1 revision(s)  Change an AIP procedure as an instruction says: ...
make_procedure   @1  1 revision(s)  Build an AIP procedure from a description: ...
aip: forbidden: ravi may not see the procedure 'lending_loan_review': that needs the role `aip:run:lending_loan_review` or `aip:audit:lending_loan_review` (or one whose pattern covers that name, such as `aip:run:lending_*`), or `aip:publish`
[ {
  "operationType" : "DELETE",
  "resourcePath" : "users/9863dac5-7aa1-46c5-bd89-c42483da5cd5/groups/995de72c-e00f-40b2-a881-d40242923c2f"
}, {
  "operationType" : "CREATE",
  "resourcePath" : "users/9863dac5-7aa1-46c5-bd89-c42483da5cd5/groups/995de72c-e00f-40b2-a881-d40242923c2f"
} ]
```

Only the four that ship are left. The last answer is Keycloak's record of the two changes to
Ravi's membership, joining in step 4 and leaving now: the identity provider, not AIP, is where
"who could run this, and since when" is answered. Then Mei, the auditor: sign in as `mei` with
the password `mei-demo`.

```bash
aip logout
aip login
aip runs
aip audit missing-fields
aip audit missing-fields --name 'hr_*'
aip run lending_loan_review -i '{"note": "hello"}' > /dev/null
```

```text
signed out of http://127.0.0.1:8250
to sign in to http://127.0.0.1:8250, open http://localhost:8080/realms/acme/device in any browser and enter the code LVJG-ZPJF
(or open http://localhost:8080/realms/acme/device?user_code=LVJG-ZPJF, which carries the code)
waiting for http://localhost:8080/realms/acme ...
signed in to http://127.0.0.1:8250 as mei
RUN               NAME                   STATUS  AGENT  STARTED                        UPDATED
433720dd1aae4070  lending_loan_review@1  paused  cli    2026-12-24T04:44:32.419+00:00  2026-12-24T04:44:32.420+00:00
aip: covered lending_loan_review: the procedures asked about that you may audit
[
  {
    "name": "lending_loan_review",
    "use_when": 0,
    "do_not_use_when": 0,
    "avoid": 0
  }
]
aip: forbidden: mei may not read other users' runs of any procedure matching 'hr_*': that needs an `aip:audit:` role that covers one, such as `aip:audit:hr_*`
aip: not recorded: forbidden: mei may not record a run of the procedure 'lending_loan_review': that needs the role `aip:run:lending_loan_review` (or one whose pattern covers that name, such as `aip:run:lending_*`); the next stop will try again
```

Mei reads Ravi's run, and an audit query answers about the lending procedure alone, saying so
(`covered`), since the store holds another that the role does not reach. What is wholly outside
the role is refused, not answered with nothing. And a run Mei starts is not recorded, since
auditing is not running.

**9. The hosted console**, if you want to see it sign in. Write the page and serve it at the
address step 2 registered:

```bash
npx aip-console --static ./console-site --server http://127.0.0.1:8250
python3 -m http.server 8300 --bind 127.0.0.1 --directory console-site
```

Open `http://localhost:8300/` (again `localhost`: the redirect address is compared letter for
letter), press "Sign in", and sign in as `mei`. The header says `mei · aip:audit:lending_*`,
and the catalog, the history and the audit page hold what her role covers. The server needs no
`allow_origins` line here, because it always answers a page on this machine; for a page
anywhere else it does.

**10. Clean up.** Stop the server and the page with Ctrl-C, then:

```bash
aip logout
aip config server local        # or the server you had before
docker rm -f aip-keycloak
cd .. && rm -r aip-access-demo
```

What was checked: every command above was run as written on 2026-12-23, on macOS, against
Keycloak 26.8.4 in Docker with `aip` from this repository at the commit that added this
section, and the outputs shown are that run's. Three things in the run stood in for a person
or a release. The two `aip login` sign-ins and the console's were made in a headless browser
driven by a script, which opened the address `aip login` printed, typed the name and the
password and pressed "Yes", as a person would. The console of step 9 was built from this
repository (`node console/bin/aip-console.mjs --static`), since `aip-console` for 0.10 was not
on npm yet. And the `aip` commands ran with `AIP_CONFIG`, `AIP_HOME` and `AIP_SERVER_CONFIG`
pointing into a scratch folder, the last at the `aip-server.toml` of step 6. Beside the steps
as written, these were tried the same day against the same Keycloak version:

- A role name with `:` and `*` is accepted for a client role and for a realm role, through
  `kcadm.sh`. The admin console's own form was not tried.
- Without the audience mapper of step 2 a person's pass has `"aud": "account"` and the server
  refuses it; with it, `["aip", "account"]`.
- `offline_access` is granted and a renewal token comes back, for `aip login` and for the
  console. A kept pass marked as run out in the client's config was renewed by the next
  command, and step 8 waited out a real one. The service account's secret is accepted in the
  form's body.
- A run's `user` is `ravi` for the person and `service-account-aip-ci` for the service account
  (given `aip:run:lending_*` for that check), each with Keycloak's id for them as `user_id`.
- The console, also under a path of its own (`http://localhost:8301/console/`, registered with
  the trailing `/`): sign-in, the catalog, the history and the audit page, a renewal, and "sign
  out", which came straight back with no confirmation page and left Keycloak asking for the
  password again. With the console's origin missing from "Web origins", the sign-in fails at the
  token endpoint, which the browser blocks; the discovery document is answered to any origin.
- A renewal token outlives a sign-out on Keycloak. The one a tab held was still honoured after
  the console's "sign out", because a token asked for with `offline_access` does not end with
  the browser's session; the realm's "Offline Session Idle" is 30 days. Signing the user out of
  every session as an administrator (`kc create users/<id>/logout -r acme`) ended every renewal
  token of theirs, and the next `aip` command that had to renew said `signed out: run
  `aip login``.

What was not: any other identity provider. Entra, Okta, authentik and Zitadel have not been
tried, and each may want something this page does not say. Two things are fixed in the client
and may not suit one of them: it asks for the scopes `openid profile email offline_access` and
no other, and a service account's exchange sends no scope at all. Entra, for one, is understood
to issue a pass for an application of your own only when asked for a scope of that application
(`api://<application>/.default`), which the client cannot be told to ask for; that was not
tried. Nor were a Keycloak behind HTTPS on another machine, Keycloak's production mode, or an
`[access.roles]` map against a real provider (the test suite covers the map). And where a step
says where a setting is in Keycloak's admin console, that is from Keycloak's documentation: the
steps were run with `kcadm.sh`, and the admin console was not clicked through.

What was checked: a server on the Neo4j backend was started, listed and published to on
2026-11-17 against a local Neo4j, and the server's test suite runs over Neo4j as well as Relate.
An Aura instance, a server on a remote machine, and the console pointed at one were not run for
this page; that is [#31](https://github.com/zach-blumenfeld/aip/issues/31).

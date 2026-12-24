# Running a procedure

How to run a procedure with the `aip` command: what to configure, how a run moves and pauses,
how to answer it, and where the run is kept. A procedure is a folder holding `procedure.aip`
(the language: [`docs/language/spec.md`](language/spec.md)); the compiler turns it into a
bundle, one `.rl` file. What running one requires of any runtime is
[`docs/language/runtime.md`](language/runtime.md); every JSON object the CLI prints is in
[`docs/cli-json.md`](cli-json.md), field by field. This page is the tour between them.

The outputs below were recorded from this checkout with no server and no decision model
configured. Run ids, times and paths will differ on yours; the run id is shown as
`4f1c9a2e7b3d5068` and the home directory as `/home/you`, as in the other docs.

## Install and configure

```sh
curl -sSfL https://aipgraph.org/install.sh | bash
aip --version
```

```
aip 0.9.2 language 0.9
```

The installer puts `agent-instruction-protocol` in place with uv, sets `aip config server local`,
and installs the `aip` skill into the agents it finds. `aip config` with no arguments shows
where this client points. A clean config, before the installer has set the server:

```
$ aip config
server: none (runs are not recorded; run `aip config server local` to record runs on this machine, or `aip config server URL` for a server elsewhere)
decision model: none (a Decide fails the run with no_decision_model; run `aip config --decision-model-key KEY`, and `aip config --decision-model URL` for an endpoint other than TypeSafe's)
batch: 10
script timeout: 300 seconds per script
agent:
  model uri:   none
  model name:  none
  model key:   none
  `aip agent` refuses to start: its model uri, model name and model key are not set: `aip config agent --model-uri URL --model-name NAME --model-key KEY`, or AIP_AGENT_MODEL_URI, AIP_AGENT_MODEL_NAME and AIP_AGENT_MODEL_KEY
```

The file is `~/.config/aip/config.json` (`AIP_CONFIG` moves it). Each setting has an
environment variable that overrides the file for one command:

| Setting | `aip config` | Environment | Default |
|---|---|---|---|
| where runs are recorded, and the catalog | `server local`, `server URL` (with `--token T`), `server none` | `AIP_SERVER`, `AIP_TOKEN` | none; the installer sets `local` |
| who you are on a server with an identity provider | `aip login`, `aip logout` (below) | `AIP_CLIENT_ID`, `AIP_CLIENT_SECRET` (a service account) | not signed in |
| the decision model's endpoint | `--decision-model URL` | `AIP_DECISION_MODEL` | `https://api.typesafe.ai`, TypeSafe's |
| the decision model's key | `--decision-model-key KEY` | `AIP_DECISION_MODEL_KEY` | none: a `Decide` fails the run |
| `For` passes run at once | `--batch N` | `AIP_BATCH` | 10 |
| seconds one script may run | `--script-timeout N` (`0` or `none`: no cap) | `AIP_SCRIPT_TIMEOUT` | 300 |
| the chat model `aip agent` asks | `agent --model-uri URL --model-name NAME --model-key KEY` | `AIP_AGENT_MODEL_URI`, `AIP_AGENT_MODEL_NAME`, `AIP_AGENT_MODEL_KEY` | none: `aip agent` needs all three |

An empty string forgets a setting (`aip config --decision-model-key ""`); `aip config --clear`
forgets them all. Keys are never printed. `aip config server local` records runs on this
machine with nothing to start: the first command that needs a server starts one on the loopback
interface and it stops when idle ([`docs/server-design.md`](server-design.md), The local server).

With a server configured, the line under `server:` says where that server keeps the catalog and
the runs, as the server itself says:

```
$ aip config server local
wrote /home/you/.config/aip/config.json
server: local  http://127.0.0.1:8247, started when a command needs it  (from /home/you/.config/aip/config.json)
store:  relate file /home/you/.local/share/aip/server/store.rl  (the local server is not running; it opens this file when a command starts it)
```

Once a command has started the local server the line is `store:  relate file <path>`; for a
server on Neo4j, or on a Relate file served over Bolt, it is `store:  neo4j at
bolt://127.0.0.1:7687`, the address without the user or the password. `aip config` never starts
the local server to print it. When the server does not answer the line is `store:  unknown:
<url> is not answering`, and when it answers without saying, because it is older than 0.10.0 or
your token or sign-in may not read there, `store:  unknown: the server does not say (...)`; the
command succeeds either way, after two seconds at most.

The local server and an `aip server` started by hand with no `--path` open the same file,
`~/.local/share/aip/server/store.rl`, so they show the same procedures and the same runs. One
process holds a Relate file at a time: whichever starts second is refused, in a sentence that
names the file. Give a server a file of its own with `aip server --path FILE`, and move the
local server's with `AIP_LOCAL_DATA`; `aip config` shows which file the configured server is on.

**Signing in.** A server elsewhere is open, takes a token (`aip config server URL --token T`), or
uses an identity provider, a separate system that holds its users and their roles. On the last
kind a call with no sign-in is refused with `this server uses an identity provider; run
`aip login``. `aip login` prints an address and a code: open the address in any browser, on this
machine or another, sign in there and enter the code, and the command returns once you have.

```text
$ aip login
to sign in to https://aip.example.com, open https://id.example.com/device in any browser and enter the code WDJB-MJHT
waiting for https://id.example.com ...
signed in to https://aip.example.com as zach
```

The identity provider issues a pass, which is short-lived, and a token that renews it. Both are
kept in the config file, which only you can read, under the server's address, and a pass is
never sent to any other server: point `aip config server` elsewhere and the sign-in stays where
it is, unused, until you point back. From then on every `aip` command, the SDK and `aip mcp` on
this machine act as you on that server, so a run an agent starts here carries you as its `user`
and the agent as its `agent`. A pass about to run out is renewed before the call, with nothing
for you to do. When the provider no longer renews it (you were signed out there, or were away
longer than it allows) the command fails with `signed out: run `aip login``. `aip logout` forgets
the pass and its renewal token, and `aip config` shows who is signed in (`signed in: zach`),
never the pass. `aip login --pass` prints the current pass, renewed if need be, for a program
that calls the server itself. On a server that is open or takes tokens, `aip login` says there
is nothing to sign in to and changes nothing.

An agent with no person behind it does not sign in this way. It is given a service account of
the identity provider, an id and a secret, in `AIP_CLIENT_ID` and `AIP_CLIENT_SECRET`: with both
set the client fetches a pass for the account, renews it the same way, writes nothing to the
config file, and its runs are recorded under the account's name. The two variables come before
a sign-in kept by `aip login`, and change nothing on a server that is open or takes tokens.

aip calls no chat model unless you ask it to. A `Decide` step asks the decision model, as it
always has, and that is a model of one narrow kind: questions in, typed answers with their
confidence out. Everything else a model might do in a run, the `Task_Agent` steps, is handed to
whoever runs the procedure. The runtime never calls a chat model for them. `aip agent` is a
small harness that ships with aip and drives runs from outside, as any agent does: it answers
each pause with one call to the model you configured, and the record says it answered.

## Run a procedure

`aip run` takes a target in any of three forms: a program folder (the directory holding
`procedure.aip`), a bundle (`file.rl`), or a published name (`billing_support`, or
`billing_support@2` for one revision). `aip info <target>` says what it does, what it needs and
what it returns, and `--example-inputs` prints the inputs to fill in. The examples used below are
in the repository under `examples/language/` and in the installed package: `aip example` lists
them and `aip example billing-support-agent` writes one out as `./billing-support-agent`.

```
$ aip info examples/language/billing-support-agent --example-inputs
{
  "message": "<string>"
}
```

```
$ aip run examples/language/billing-support-agent -i '{"message": "I was charged twice for March. Could you check?"}'
{
  "paused": "task",
  "step": "triage",
  "tasks": [
    {
      "index": 0,
      "pass": null,
      "passes": [],
      "prompt": "Read the customer's message and classify it.\n\nCustomer message:\nI was charged twice for March. Could you check?\n\nAnswer `billing` with true when the message is about a charge, invoice, refund, or\nsubscription payment, and `tone` with `angry` for explicit frustration, threats to cancel,\nor demands, else `calm`.",
      "state": {
        "message": "I was charged twice for March. Could you check?"
      },
      "references": [],
      "answer_with": {
        "billing": "true_or_false",
        "tone": "choice"
      },
      "labels": {
        "tone": [
          "angry",
          "calm"
        ]
      }
    }
  ],
  "hint": "answer with {\"billing\": true | false, \"tone\": \"angry\" | \"calm\"}; the bare value is enough for a true_or_false, choice or score key ({\"value\": ...} is the same answer)",
  "run_id": "4f1c9a2e7b3d5068",
  "run_file": "/home/you/.aip/runs/4f1c9a2e7b3d5068.json"
}
aip: not recorded: no server is configured; run `aip config server local` to record runs on this machine, or `aip config server URL` for a server elsewhere
```

(The last line is on stderr.) `-i` (`--inputs`) and `--answers` take JSON inline, `@path` for a
file, or `-` for stdin. Every run runs on this machine, whatever the target: a folder is compiled,
an `.rl` verified, a name fetched from the server (or taken from the cache, where `aip pull` put
it earlier), and the bundle is kept in `~/.aip/bundles/<bundle id>.rl` (`AIP_HOME` moves
`~/.aip`). A run stays on the exact bundle it started on, whatever happens to the folder after.
A name on its own means the published procedure: `aip run billing_support` runs the catalog's
`billing_support`. To run a folder, write it as a path: `aip run ./billing_support`. When both
exist, the name runs the published one and a line on stderr says the folder is not what ran.
(A name the catalog does not have falls back to a folder of that name. `aip info` reads a name
the same way; `aip publish`, `aip compile` and `aip fmt` always mean the folder.)

The run goes step by step until it pauses, ends, or fails, and prints one JSON object on stdout
for how it stopped:

| exit code | printed | what to do |
|---|---|---|
| 0 | `{"paused": "task", ...}` | answer the tasks with `aip resume` |
| 0 | `{"done": true, "result": {...}, ...}` | nothing: `result` is the outcome |
| 1 | `{"error": <kind>, ...}` | read `message`; when `resumable` is true, fix the cause and `aip resume` |

Other flags on `run`: `--workdir DIR` (the run's working directory, below; default the current
one), `--batch N` (for this run), `--agent A` and `--session S` (who is running, for the record;
default `AIP_AGENT`, else `cli`, and `AIP_SESSION`), `--force` (run a retired `name@rev`),
`--progress` (one JSON line per step as it is written, then the final object on one line) and
`--debug` (a traceback on stderr when the command itself fails).

## Answer a pause

Only a `Task_Agent` step pauses. Each task carries its `prompt`, the `state` it reads,
`references` to load only if the prompt calls for them, `answer_with` (the keys to answer and
their types) and `labels` (the values a `choice` or `score` key may take). Do the task, then
answer with every key of `answer_with` and nothing else:

```
$ aip resume 4f1c9a2e7b3d5068 --answers '{"billing": true, "tone": "calm"}' --progress
{"event": "step", "step": "triage", "kind": "Task_Agent", "pass": null, "passes": [], "answered_by": {"agent": "cli", "session": null}, "seconds": 0.003}
{"event": "step", "step": "by_tone", "kind": "Route", "pass": null, "passes": [], "to": "reply", "seconds": 0.0}
{"paused": "task", "step": "reply", "tasks": [{"index": 0, ..., "answer_with": {"reply": "string"}, "labels": {}}], "hint": "answer with {\"reply\": <string>}", "run_id": "4f1c9a2e7b3d5068", "run_file": "/home/you/.aip/runs/4f1c9a2e7b3d5068.json"}
```

The route was the procedure's: on `angry` it would have run its own script to open a ticket, and
no task would have asked for a reply. One more answer and the run is done:

```
$ aip resume 4f1c9a2e7b3d5068 --answers '{"reply": "Sorry about that; duplicate charges are refunded in full within 5 business days."}'
{
  "done": true,
  "result": {
    "message": "I was charged twice for March. Could you check?",
    "reply": "Sorry about that; duplicate charges are refunded in full within 5 business days."
  },
  "run_id": "4f1c9a2e7b3d5068",
  "run_file": "/home/you/.aip/runs/4f1c9a2e7b3d5068.json"
}
```

- **Several tasks.** Inside a `For` loop the passes run in batches (`--batch`), and every pass
  waiting at the same step goes out as one pause with one task per pass. Answer them all in one
  `resume`, keyed by each task's `index`: `{"0": {"reply": "..."}, "1": {"reply": "..."}}`. The
  `hint` shows the shape.
- **Answers are strict.** A key missing, a key the task did not ask for, a value outside the
  labels, or a task left out is refused as `invalid_output` naming each one; nothing is applied
  and the same pause waits to be answered again. Answering `{"billing": true}` above gives
  `"error": "invalid_output"`, `"missing": ["tone"]`, `"resumable": true`.
- **What it took.** An agent may say what answering cost it, for the record:
  `aip resume <run_id> --answers ... --work '{"model": "my-model", "tool_calls": 2, "tokens": 1200, "seconds": 4.5}'`
  (keyed by task index, like the answers, when the pause has several tasks). aip checks none of
  it, and keeps it on the task's history entry marked `reported`.

`aip resume` works from any directory, by run id or by the run file's path.

## Retry a failed step

A step that fails while running (a script exits non-zero or runs past the timeout, the machine
lacks what `Requires` names, the decision model is missing or fails) leaves the run at the state
before it, and the error says `"resumable": true`. Fix the cause and run `aip resume <run_id>`
with no answers: the step runs again, from the same bundle, and the run carries on. Here a second
run of `billing-support-agent`, on `Fix it today or I cancel.`, was answered `angry`, which sends
it to the `escalate` script, with the script cap set to 0.001 seconds (`AIP_SCRIPT_TIMEOUT=0.001`);
the retry ran without it:

```
$ aip resume 7d20b9e4c1a65f38 --answers '{"billing": true, "tone": "angry"}'
{
  "error": "timeout",
  "step": "escalate",
  "message": "the script scripts/escalate.py did not finish within 0.001 seconds, the cap on one script (`aip config --script-timeout N` or AIP_SCRIPT_TIMEOUT raises it); resume the run to try it again",
  "script": "scripts/escalate.py",
  "seconds": 0.001,
  "pass": null,
  "passes": [],
  "run_id": "7d20b9e4c1a65f38",
  "resumable": true,
  "run_file": "/home/you/.aip/runs/7d20b9e4c1a65f38.json"
}
$ aip resume 7d20b9e4c1a65f38 --progress
{"event": "step", "step": "escalate", "kind": "Execute", "pass": null, "passes": [], "seconds": 0.016}
{"event": "step", "step": "end", "kind": "End", "pass": null, "passes": [], "seconds": 0.0}
{"done": true, "result": {"message": "Fix it today or I cancel.", "ticket_id": 76495, "queue": "tier2"}, "run_id": "7d20b9e4c1a65f38", "run_file": "/home/you/.aip/runs/7d20b9e4c1a65f38.json"}
```

A loop that reaches its cap with `Else_Fail` (`loop_cap`) is the one failure a retry cannot
help: `resumable` is false and the run is over. An error before any step ran (inputs that do not
fit `Start`, a target that cannot be found or compiled) writes no run file: fix it and `aip run`
again. `aip resume` on a run that is done answers `not_paused`.

## aip agent: hand over the whole task

`aip agent` does a task with the catalog's procedures, with a chat model of your choosing
answering every pause. It drives the `assist` procedure from outside the run, as any agent does
with `aip run` and `aip resume`:

```
aip config agent --model-uri https://api.example.com/v1 --model-name <model> --model-key KEY
aip agent "count the lines mentioning refund in each .txt file in ./notes"
aip agent --session ID "the notes are in ./meeting-notes"   # the reply to its question
```

- The endpoint is any that speaks OpenAI Chat Completions, and it, the model's name and the key
  are yours to choose: none has a default. It refuses before starting when one of the three is
  not configured (`invalid_input`, naming the ones missing and the config line).
- `assist` searches the catalog, runs what fits, builds a procedure with `build_procedure` when
  nothing does, publishes it under a new name and runs it, and finishes with a note: the result,
  or a question for you. It prints that run as `aip run` does, with its `session` (and the
  `export AIP_SESSION=...` line on stderr); your next `aip agent` in that session is the reply,
  and what it asked is read from the record.
- The model answers each pause in one call, with no tools: the pause's prompt, state and the text
  of the files it references are the whole message, and its JSON answer goes in through `resume`.
  A refused answer goes back to it with the reasons, up to three times; then the run is left
  paused, and the command prints it paused.
- Every run it starts, `assist`'s and the ones beneath it, is recorded as agent `agent` in the
  session it prints, so `aip runs --session ID` shows all of it. Each answer is recorded as
  `answered_by: {"agent": "agent", "model": <the id the endpoint reported>}` with its tokens,
  `work: "reported"`.

The details, and what `assist` may and may not do, are in [`docs/agent.md`](agent.md).

## Where runs are kept, and how to look at them

Every stop writes the run file, `~/.aip/runs/<run_id>.json`: the whole run, its state, its
history (one entry per step run, every loop pass included), the pending pause or the error, and
its working directory. That is what lets `aip resume` work from anywhere. Do not edit it.

When a server is configured, the run is also posted there at every stop, and the printed object
carries `"recorded": true` (or `false`, with the reason on stderr; the next stop tries again). The
reason is the server's own sentence when it refuses to record the run, as a server with an
identity provider does for a caller whose roles do not cover the procedure: the run happens on
your machine, so it goes on and finishes either way. A sign-in that has run out is reported the
same way (`not recorded: signed out: run `aip login``). A
run of a folder or a file is recorded as a run of a *draft* bundle, unless the server holds that
very bundle as a published revision. With no server the run works the same and is not recorded.

```
$ aip runs
RUN               NAME                           STATUS  AGENT  STARTED                        UPDATED
4f1c9a2e7b3d5068  billing_support_agent (draft)  done    cli    2026-11-10T22:55:30.768+00:00  2026-11-10T22:55:31.016+00:00

$ aip runs 4f1c9a2e7b3d5068
run 4f1c9a2e7b3d5068  billing_support_agent  draft  done
  bundle    6e98638919e8fdeb81c8f0b06626162323fd8dd69ae6f95d7f0791ad9cbaaad2
  target    /home/you/aip/examples/language/billing-support-agent
  agent     cli   session -   user -
  started   2026-11-10T22:55:30.768+00:00   finished 2026-11-10T22:55:31.016+00:00

STEP     KIND        PASS  WHEN          +MS  WHAT
start    Start       -     22:55:30.771    3  message
triage   Task_Agent  -     22:55:30.934    3  answered by cli after 0.2s -> billing=true, tone=calm
by_tone  Route       -     22:55:30.934    0  -> reply  (tone is calm)
reply    Task_Agent  -     22:55:31.016    1  answered by cli (my-model), reported: 2 tool calls, 1200 tokens, 4.5s -> reply
end      End         -     22:55:31.016    0  message, reply

result: {"message": "I was charged twice for March. Could you check?", "reply": "Sorry about that; duplicate charges are refunded in full within 5 business days."}
```

(The `reply` row is the answer given with `--work` above; an `aip agent` answer reads the same,
`answered by agent (<model>), reported: ...`.) `aip runs` lists the server's runs when one is configured, else
this machine's run files, and filters by `--name`, `--status`, `--agent`, `--session`, `--user`,
`--draft` or `--published`; `aip runs <run_id> --json` prints the whole record.

Over the server's record:

- `aip audit` lists the audit queries and `aip audit <query>` runs one (which routes fired their
  confidence check, which scripts fail, which branches no run took, and more;
  [`docs/server-design.md`](server-design.md), Audit). `--name` takes a procedure's name or a
  pattern such as `'lending_*'`. The server answers these and keeps no
  query of your own: for a question they do not answer, export the runs and query the file, or
  query the database with its operator's leave.
- `aip export runs [name] -o FILE` writes the matching runs and the procedures they ran as one
  file that opens with no server ([`docs/language/queries.md`](language/queries.md) has queries
  over it).
- The console, the npm package `aip-console`, shows the same runs over the step graph.

The catalog commands work against the configured server: `aip search`, `aip list`, `aip publish
<folder>` (prints `name@revision`; `--draft` keeps it out of the catalog), `aip get <name>`
(writes the program folder back), `aip pull <name>` (caches the bundle so `aip run <name>` works
offline), `aip pin` and `aip retire`. `aip compile` and `aip fmt` need no server.

## Scripts

An `Execute` step runs its script on this machine, from the bundle's files unpacked under
`~/.aip/cache/<bundle id>/`. The script gets one JSON object on stdin (`state`, the keys the step
reads; `assets`, the files it `Use`s; `expects`, the keys it must produce) and prints one JSON
object on stdout. It starts in the run's working directory (`--workdir`, kept in the run file,
so a resume from elsewhere uses the same one), so a relative path it opens is the run's file, and
runs with your environment plus `AIP_WORKDIR`, that directory, and `AIP_BUNDLE`, the unpacked
bundle its own files are under. Before the first script of a run, the machine is checked
against the procedure's `Requires`, and everything missing is named at once (`requires_unmet`).

One script may run for `aip config --script-timeout` seconds (`AIP_SCRIPT_TIMEOUT`; 300 by
default; `0` or `none` for no cap). That is the only cap on a script, wherever one runs: `run`,
`resume`, and the runs `aip agent` drives. A script past the cap fails the step with `timeout`, which names the
setting and is resumable.

A script runs as you, with your credentials, your files and your network. Running a procedure
means trusting its scripts: read them (`aip get <name>` writes the folder; a bundle's files are in
the cache) before running a procedure you did not write, and above all one a model wrote.
`build_procedure` tries the draft it writes without running any of its scripts (the SDK's
`Client.run(..., scripts=False)`, which stops at the first `Execute` with `script_not_run`), and
the Studio shows a draft's scripts before it runs.

## The decision model

A `Decide` step puts its questions to the decision model and records its answers whole, each
with a confidence and probabilities that a route or an aggregation may check. The model is an
endpoint with the TypeSafe API shape: `aip config --decision-model-key KEY` is enough for
TypeSafe's, and `aip config --decision-model URL` points at another endpoint with the same shape.
A `Decide` is never answered by hand; a procedure that wants the agent to decide uses a
`Task_Agent`, as `billing-support-agent` does.

With no model configured, `aip run` warns on stderr before the first step when the procedure has
a `Decide` (the object it prints carries the same sentence as `warning`), and a run that reaches
one fails there, resumable:

```
$ aip run examples/language/billing-support -i '{"message": "I was charged twice"}'
{
  "error": "no_decision_model",
  "step": "triage",
  "message": "triage is a decision and no decision model is configured; a Decide is always answered by a decision model, so configure one: run `aip config --decision-model-key KEY`, and `aip config --decision-model URL` for an endpoint other than TypeSafe's; then `aip resume <run_id>` asks it",
  ...
  "resumable": true,
  ...
}
```

Configure the model, then `aip resume <run_id>` with no answers asks it. A model that fails
(unreachable, the key refused, a reply that is not an answer) fails the step as
`decision_model_failed`, retried the same way. `AIP_DECISION_MODEL_KEY=` set to nothing runs one
command with no model whatever the file says.

## Errors

Every error has `error` (the kind), `step`, `message`, `run_id` and `resumable`:

| kind | in short |
|---|---|
| `invalid_input` | the inputs, a target, a run id or a JSON argument cannot be used |
| `invalid_output` | a script's result or an answer does not fit the step's keys; an answer's pause stands |
| `no_branch` | a route read a value none of its branches names |
| `script_failed`, `timeout`, `requires_unmet` | a script could not run or finish |
| `no_decision_model`, `decision_model_failed` | a `Decide` had no model, or the model failed |
| `loop_cap` | a loop ran out of passes; not resumable |
| `not_paused` | `resume` on a run with nothing to answer or retry |
| `server` | anything else |

The extra keys of each, and every example, are in [`docs/cli-json.md`](cli-json.md).

## Other ways in

The same runs, the same run files and the same record, from elsewhere:

- **An agent** reads the `aip` skill (`aip skill install` writes it into the agents on this
  machine) and uses `aip run` and `aip resume` itself; `skills/aip/SKILL.md` is what it is told.
- **Python**: `aip.Client` is the runtime as a library, and every command above is one of its
  calls ([`docs/sdk.md`](sdk.md)).
- **MCP**: `aip mcp` serves `search`, `describe`, `compile`, `run`, `resume`, `agent` and `pull`
  as tools, each answering with the object the command prints ([`docs/mcp.md`](mcp.md)).

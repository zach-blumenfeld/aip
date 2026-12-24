#!/usr/bin/env node
// aip-console (also installed as aip-inspector): serve the console's page from this machine and run
// procedures through the `aip` CLI.
//
//   aip-console [--server URL | FOLDER] [--port N] [--workdir DIR] [--aip PATH]
//   aip-console --static DIR [--server URL]
//
// The page calls the AIP server directly for the catalog, the runs and the audit queries; nothing is
// proxied. Runs go through the CLI, next to the data: the page posts to this process, which spawns
// `aip run --progress` or `aip resume --progress` and relays each JSON line it prints to the page as a
// server-sent event, so scripts run here, the models are the ones this machine's `aip config` names, and
// the run is recorded on the server by the CLI itself. With a FOLDER (a program directory, one holding
// procedure.aip) instead of a server, runs are local and unrecorded and the server pages are hidden.
//
// With --static DIR nothing is served and no `aip` is run: the built page is written into DIR with a `console.json`
// naming the AIP server, for any web server to host (aip#35; aip docs/deploying.md, "A hosted, read-only console").
// That page has no process behind it, so it reads and nothing more: no Run, no Studio. The same page tells which
// it is by asking for `console.json` beside it, which this process answers with `{"launcher": true}`.
//
// Driving a run (plan C6), as `aip agent` drives `assist`: the model sits outside the run. A run started
// with `person` (a list of Task_Agent step names) stops for the page only at those steps; at any other
// pause this process runs `aip agent --answer <run_id> --progress`, where the chat model `aip config agent`
// names answers it with the call `aip agent` makes, and the run goes on, on the same stream. Without
// `person`, every pause comes to the page. The paused object that ends a driven stream carries
// `answerer: {person, reason}`: a person's step, or why the model did not answer (it gave up, no key).
//
// Endpoints, all under /console/ and only for this machine (loopback Host, same-origin posts):
//   GET  /console.json            {launcher: true}: this page has a launcher, so /console/config says the rest (a
//                                 hosted page finds its server there instead: `--static`)
//   GET  /console/config          {mode, server, local, folder, workdir, aip: {version, language}, minimum}
//   GET  /console/procedure?ref=  `aip info <ref> --json` (the folder's, in folder mode)
//   GET  /console/graph           folder mode: `aip compile --check --json` on the folder, with `source`,
//                                 the text of its procedure.aip
//   POST /console/run             {ref, inputs, session}      -> event stream of `aip run --progress`
//   POST /console/agent           {ref, inputs, person, session, studio?} -> the same, driven: the model answers every
//                                 pause but those at the `person` steps. With `studio`, recorded as the studio's (the
//                                 Studio's Run button); else as the console's
//   POST /console/resume          {run_id, answers?, session, person?, studio?, workspace?} -> event stream of `aip resume
//                                 --progress`; with `person`, driven on as above; with `studio`, recorded as the studio's
//   POST /console/cancel          {process}                   kills that `aip` and its scripts
//   GET  /console/record?run_id=  `aip runs <run_id> --json`: the run, from this machine's run file or the server
//   GET  /console/runs            `aip runs --json`; in folder mode, this machine's runs of the folder
//   POST /console/wake            starts the local server when the console's server is `aip config server local`
//   GET  /console/pass            `aip login --pass`: {pass}, the pass of whoever is signed in to the console's server with
//                                 the `aip` command, renewed if it was about to run out; {pass: null, message} when nobody
//                                 is. For a server with an identity provider (aip#55): the page sends it on its own calls,
//                                 and asks at start and again when a call answers 401. Needs aip 0.10.0 or newer
//   A `ref` of `bundle:<id>` names a draft the Studio saved in this process: the bundle `studio/save` compiled, run as
//   its .rl file (the run is recorded against that draft). /console/procedure, /console/run and /console/agent take it.
//   POST /console/studio/open     {files: [{path, text | base64, mode}], name?} -> {workspace}: a folder holding a bundle's
//                                 files (or none, for a new procedure: a placeholder folder, `new_procedure`), named `name`,
//                                 inside a working directory of its own
//   POST /console/studio/check    {workspace, source, files?} -> writes them into the folder, then `aip fmt --stdin` (when
//                                 the source parses) and `aip compile --check --json --partial --stdin`: {source (formatted),
//                                 formatted, ok, bundle_id, diagnostics, graph, partial}. `files` are changed files' text
//   POST /console/studio/read     {workspace} -> the folder as it is on disk (after a run changed it): the check's object
//                                 for its procedure.aip, with {name, files: {path: text}} (its text files) and `undo`
//   POST /console/studio/documents {workspace, documents: [{name, base64}]} -> saved under the folder's assets/docs/
//   POST /console/studio/build    {workspace, brief, title?, session} -> event stream of `aip run build_procedure`,
//                                 driven with `ask_user` the person's step, writing the folder; `title` is the name the
//                                 person gave, or none for the model to name it from the brief's subject. When the run is
//                                 done (here or after a resume) the folder is renamed to the `procedure` its result names
//   POST /console/studio/edit     {workspace, instruction, session} -> event stream of `aip run edit_procedure` on the
//                                 folder, driven, the model answering every pause. Build and edit keep the folder as it was
//                                 first:
//   POST /console/studio/undo     {workspace} -> puts back the folder as it was before the last run; the read object
//   POST /console/studio/save     {workspace, source, files?, publish?} -> writes the folder and runs `aip publish --draft
//                                 --json` (with `publish`, `aip publish --json`): {name, revision, bundle_id, existed, draft};
//                                 the bundle is kept as an .rl for the Run button (`bundle:<id>`)
//   GET  /console/settings        the chat model (`aip config agent`) and the decision model `aip config` names: {agent,
//                                 decision}, each {endpoint, model?, key (whether one is set), source (null: the defaults)}
//                                 or null; keys are never sent
//   POST /console/settings        {agent_model_uri?, agent_model_name?, agent_model_key?, decision_model?, decision_model_key?}
//                                 -> `aip config agent --model-uri/--model-name/--model-key` and `aip config
//                                 --decision-model/--decision-model-key`; the settings as GET answers them
//
// An event stream sends `event: process` (its id, to cancel by) first, then one `data:` event per line
// the CLI printed (step lines, the model's `answer`, `refused` and `gave_up` lines, then the final paused,
// done or error object; a paused object the model went on to answer is not relayed), then `event: exit`
// with the last process's exit code, signal and stderr. Closing the stream kills the subprocess too. Every
// run the console starts, and every answer its model gives, is recorded with `agent: console` and the
// page's `session`; the Studio's, with `agent: studio`.

import { spawn, spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { chmodSync, cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, renameSync, rmSync, statSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

/** The oldest `aip` this console speaks to: 0.9.0, language 0.9: bundles, `aip run` of a folder or a name,
 *  pauses that carry tasks, `aip runs <id> --json`, `aip compile --json` (aip docs/cli-json.md). */
export const MINIMUM_AIP = "0.9.0";

/** The oldest `aip` that signs in to a server with an identity provider (`aip login`, and `aip login --pass`, which
 *  `/console/pass` runs). Only such a server needs it, and only a 0.10.0 server is one. */
export const PASS_AIP = "0.10.0";

/** Who the console's runs are recorded as (`aip run --agent`), and the Studio's: build_procedure and edit_procedure. */
export const AGENT = "console";
export const STUDIO_AGENT = "studio";
/** The step of build_procedure the Studio's person answers; the model answers the rest (plan C6). */
export const STUDIO_PERSON = ["ask_user"];

const DIST = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "dist");
const TYPES = {
  ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon", ".json": "application/json",
  ".woff2": "font/woff2", ".map": "application/json",
};
const STDERR_LIMIT = 64 * 1024;

// ------------------------------------------------------------------ versions (PEP 440, the subset aip uses)

/** A comparable key for `N(.N)*[(a|b|rc)N][.postN][.devN]`, or null when the text is not one. */
export function versionKey(text) {
  const m = /^(\d+(?:\.\d+)*)(?:(a|b|rc)(\d+))?(?:\.post(\d+))?(?:\.dev(\d+))?$/.exec(text.trim());
  if (!m) return null;
  const release = m[1].split(".").map(Number);
  while (release.length < 4) release.push(0);
  const [, , pre, preN, post, dev] = m;
  // 1.0.dev0 < 1.0a0 < 1.0b0 < 1.0rc0 < 1.0 < 1.0.post0; a .devN sorts before the same version without it.
  const preRank = pre ? { a: 0, b: 1, rc: 2 }[pre] : (dev !== undefined && post === undefined ? -1 : 3);
  return [...release, preRank, pre ? Number(preN) : 0, post !== undefined ? Number(post) : -1,
          dev !== undefined ? Number(dev) : Infinity];
}

export function compareVersions(a, b) {
  const ka = versionKey(a), kb = versionKey(b);
  for (let i = 0; i < ka.length; i++) if (ka[i] !== kb[i]) return ka[i] < kb[i] ? -1 : 1;
  return 0;
}

/** What `aip --version` printed, read: `{version, language}`, or null when the line is not the 0.9 one
 *  (`aip <version> language <language>`; through 0.8 it said `format`). */
export function parseVersionLine(line) {
  const m = /^aip (\S+) language (\S+)$/.exec(line.trim());
  return m && versionKey(m[1]) !== null ? { version: m[1], language: m[2] } : null;
}

/** `aip --version`: `{version, language}`, or `{problem}` saying why this aip cannot be used. */
export function checkAip(bin) {
  const out = spawnSync(bin, ["--version"], { encoding: "utf8" });
  const install = "Install or upgrade it: `uv tool install --upgrade 'agent-instruction-protocol[server]'` (or the installer, " +
                  "`curl -sSfL https://raw.githubusercontent.com/zach-blumenfeld/aip/main/install.sh | bash`), " +
                  "or point --aip (or AIP_BIN) at one.";
  if (out.error) {
    return { problem: `aip-console needs the aip CLI (${MINIMUM_AIP} or newer), and \`${bin}\` could not be run ` +
                      `(${out.error.code ?? out.error.message}). ${install}` };
  }
  const line = `${out.stdout ?? ""}`.trim().split("\n")[0] ?? "";
  const found = out.status === 0 ? parseVersionLine(line) : null;
  if (!found) {
    const said = (line || `${out.stderr ?? ""}`.trim().split("\n")[0] || `exit ${out.status}`);
    return { problem: `aip-console needs aip ${MINIMUM_AIP} or newer; \`${bin} --version\` said "${said}", ` +
                      `which is older than the console's CLI contract. ${install}` };
  }
  if (compareVersions(found.version, MINIMUM_AIP) < 0) {
    return { problem: `aip-console needs aip ${MINIMUM_AIP} or newer; \`${bin}\` is aip ${found.version}. ${install}` };
  }
  return found;
}

/** The `server:` line of `aip config`, read: `{server, local}`. `server` is null for `none`; `local` says it is
 *  the one a command starts on this machine (`server: local  http://127.0.0.1:8247, started when ...`). */
export function parseConfiguredServer(text) {
  const m = /^server: (\S+)(?:[ \t]+(\S+))?/m.exec(text ?? "");
  if (!m || m[1] === "none") return { server: null, local: false };
  if (m[1] === "local") return { server: (m[2] ?? "").replace(/,$/, "") || null, local: true };
  return { server: m[1], local: false };
}

function configuredServer(bin) {
  return parseConfiguredServer(spawnSync(bin, ["config"], { encoding: "utf8" }).stdout);
}

/** The models `aip config` names, read: `{agent, decision}`. `agent` is the `agent:` block (the chat model `aip agent`
 *  answers pauses with, and the console's driven runs: `{endpoint, model, key, source}`; `endpoint` and `model` are null
 *  where `aip config` shows `none`, since neither has a default, and `source` is null when nothing is set), or null
 *  when the block is missing; `decision` the `decision model:` line, or null when
 *  none is configured. `key` says whether one is set; `aip config` never prints a key, so neither does this. */
export function parseModels(text) {
  const t = text ?? "";
  const agent = /^agent:(?:[ \t]+\(from ([^)\n]*)\))?[ \t]*\n[ \t]+model uri:[ \t]+(\S+)[ \t]*\n[ \t]+model name:[ \t]+(\S+)[ \t]*\n[ \t]+model key:[ \t]+(set|none)/m.exec(t);
  const decision = /^decision model: (\S+)(?:\s+\(TypeSafe's, the default\))?\s+key: (set|none)\s+\(from ([^)]*)\)/m.exec(t);
  const set = (v) => (v === "none" ? null : v);
  return {
    agent: agent ? { endpoint: set(agent[2]), model: set(agent[3]), key: agent[4] === "set", source: agent[1] ?? null } : null,
    decision: decision ? { endpoint: decision[1], model: null, key: decision[2] === "set", source: decision[3] } : null,
  };
}

// ------------------------------------------------------------------ arguments

const USAGE = `usage: aip-console [--server URL | FOLDER] [--port N] [--workdir DIR] [--aip PATH]
       aip-console --static DIR [--server URL]

  --server URL   the AIP server the page reads and the runs are recorded on (default: what \`aip config\` names;
                 \`local\` is the server aip starts on this machine when a command needs it)
  FOLDER         a program directory (procedure.aip) instead: runs are local and unrecorded, and the catalog,
                 history and audit pages are hidden
  --port N       where to serve the console (default 4280; 0 picks a free port)
  --workdir DIR  the runs' working directory, where scripts read and write files (default the current one)
  --aip PATH     the aip CLI to run (default $AIP_BIN, else \`aip\` on PATH); needs ${MINIMUM_AIP} or newer
  --static DIR   serve nothing: write the hosted, read-only console into DIR, static files for any web server,
                 with a console.json naming --server (an address, a path on the page's own host such as /api, or
                 left out when a reverse proxy serves the page and the AIP server from one address). No Run, no Studio`;

function parseArgs(argv) {
  const args = { port: 4280, workdir: process.cwd(), aip: process.env.AIP_BIN || "aip" };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const value = () => {
      if (i + 1 >= argv.length) fail(`${a} needs a value`);
      return argv[++i];
    };
    if (a === "--server") args.server = value();
    else if (a === "--port") args.port = Number(value());
    else if (a === "--workdir") args.workdir = path.resolve(value());
    else if (a === "--aip") args.aip = value();
    else if (a === "--static") args.static = path.resolve(value());
    else if (a === "-h" || a === "--help") { console.log(USAGE); process.exit(0); }
    else if (a.startsWith("-")) fail(`unknown option ${a}`);
    else if (args.target === undefined) args.target = a;
    else fail(`unexpected argument ${a}`);
  }
  if (!Number.isInteger(args.port) || args.port < 0) fail("--port must be a number");
  return args;
}

function fail(message) {
  console.error(`aip-console: ${message}\n\n${USAGE}`);
  process.exit(2);
}

// ------------------------------------------------------------------ the subprocesses

/** Running `aip` processes by id, so a page can cancel one. */
const running = new Map();

const SESSION = /^[A-Za-z0-9_.-]{1,64}$/;

/** The environment of one `aip`: the console's, with who is running. */
function envFor(setup, session, agent = AGENT) {
  const env = { ...setup.env, AIP_AGENT: agent };
  if (typeof session === "string" && SESSION.test(session)) env.AIP_SESSION = session;
  return env;
}

/** How many pauses the model answers on one stream before the console stops and hands the run to the page. */
export const MAX_MODEL_ANSWERS = 200;

/** The CLI's final object (paused, done or error), as against a `--progress` line. */
const isOutcome = (o) => o !== null && typeof o === "object" && !Array.isArray(o) && o.event === undefined &&
  ("paused" in o || "done" in o || "error" in o);

/** What follows a process of a driven run (plan C6), given the outcome it printed: `{answer: run_id}` to have the model
 *  answer the pause it stopped at (`aip agent --answer`), or `{final}`, the object the stream ends with. `person` is
 *  null for a run that is not driven (every pause is the page's), else the steps a person answers; `asked` the paused
 *  object the model was just asked to answer (null when the process was not `aip agent --answer`); `answers` how many
 *  the model has answered on this stream. Exported for the launcher's test. */
export function nextOf(outcome, person, asked = null, answers = 0) {
  if (asked !== null) {
    // The model could not answer: its answers were refused past the retries, or its endpoint failed.
    if (outcome && "paused" in outcome && typeof outcome.gave_up === "string") {
      const { gave_up: reason, ...paused } = outcome;
      return { final: { ...paused, answerer: { person: false, reason } } };
    }
    // `aip agent --answer` could not start (no chat model set, a bad run id): the run still waits where it was.
    if (outcome && "error" in outcome && !outcome.run_id) {
      return { final: { ...asked, answerer: { person: false, reason: outcome.message ?? String(outcome.error) } } };
    }
  }
  if (person === null || !outcome || !("paused" in outcome) || typeof outcome.run_id !== "string") return { final: outcome };
  if (person.includes(outcome.step)) return { final: { ...outcome, answerer: { person: true, reason: `${outcome.step} is a step for a person` } } };
  if (answers >= MAX_MODEL_ANSWERS) {
    return { final: { ...outcome, answerer: { person: false, reason: `the console stopped after ${answers} answers by the model` } } };
  }
  return { answer: outcome.run_id };
}

/** Spawn `aip <args>` and stream what it prints to `res` as server-sent events. With `person` (step names), the run
 *  is driven: a pause at any other step is answered by the model with `aip agent --answer <run_id> --progress`, on the
 *  same stream, until the run is done, fails, or waits for a person (`nextOf`). `onDone`, when given, is called with
 *  the run's `done` object once the last process has ended, before the stream's `exit` event (the Studio names the
 *  folder after the procedure a build wrote). */
function stream(res, setup, args, input, session, agent = AGENT, onDone = undefined, person = null) {
  const id = randomBytes(8).toString("hex");
  res.writeHead(200, { "Content-Type": "text/event-stream; charset=utf-8", "Cache-Control": "no-store", Connection: "keep-alive" });
  const send = (event, data) => res.write(`${event ? `event: ${event}\n` : ""}data: ${data}\n\n`);
  send("process", JSON.stringify({ process: id }));

  const entry = { child: null, done: false, cancelled: false };
  running.set(id, entry);
  let stderr = "";
  let answers = 0;
  const finish = (code, signal, error, final) => {
    if (entry.done) return;
    entry.done = true;
    running.delete(id);
    if (final) send(null, JSON.stringify(final));
    if (final && final.done === true && onDone) {
      try { onDone(final); } catch (e) { stderr += `\naip-console: ${e instanceof Error ? e.message : String(e)}`; }
    }
    send("exit", JSON.stringify({ code, signal, cancelled: entry.cancelled, stderr: stderr.slice(0, STDERR_LIMIT),
                                  ...(error ? { error } : {}) }));
    res.end();
  };

  /** One `aip` process; `asked` is the pause it is the model's answer to, when it is one. */
  const one = (args, input, asked) => {
    // Its own process group, so cancelling stops the scripts it started as well.
    const child = spawn(setup.aip, args, { cwd: setup.cwd, env: envFor(setup, session, agent), detached: true, stdio: ["pipe", "pipe", "pipe"] });
    entry.child = child;
    let buffered = "";
    let outcome = null;
    // Step and model lines go out as they come; the outcome waits until it is known whether the run goes on.
    const relay = (line) => {
      if (!line) return;
      let o = null;
      if (line.startsWith("{")) { try { o = JSON.parse(line); } catch { /* not the CLI's object */ } }
      if (isOutcome(o)) outcome = o;
      else send(null, line);
    };
    child.stdout.setEncoding("utf8");
    child.stdout.on("data", (chunk) => {
      buffered += chunk;
      let nl;
      while ((nl = buffered.indexOf("\n")) >= 0) {
        const line = buffered.slice(0, nl).trim();
        buffered = buffered.slice(nl + 1);
        relay(line);
      }
    });
    child.stderr.setEncoding("utf8");
    child.stderr.on("data", (chunk) => { if (stderr.length < STDERR_LIMIT) stderr += chunk; });
    let ended = false;
    child.on("error", (e) => { ended = true; finish(null, null, `could not run ${setup.aip}: ${e.message}`, outcome); });
    child.on("close", (code, signal) => {
      if (ended) return;
      ended = true;
      relay(buffered.trim());
      if (entry.cancelled || outcome === null) return finish(code, signal, undefined, outcome);
      const next = nextOf(outcome, person, asked, answers);
      if (next.final !== undefined) return finish(code, signal, undefined, next.final);
      answers += 1;
      one(["agent", "--answer", next.answer, "--progress"], undefined, outcome);
    });
    child.stdin.on("error", () => {});
    child.stdin.end(input === undefined ? "" : JSON.stringify(input));
  };
  one(args, input, null);
  // The page went away: nobody will read the outcome, so stop the run where it is.
  res.on("close", () => { if (!entry.done) kill(entry); });
}

function kill(entry) {
  entry.cancelled = true;
  try { process.kill(-entry.child.pid, "SIGTERM"); } catch { entry.child.kill("SIGTERM"); }
}

/** `aip <args>` run to its end, `input` on its stdin: `{status, stdout, stderr}`. */
function aip(setup, args, input) {
  const out = spawnSync(setup.aip, args, { cwd: setup.cwd, env: envFor(setup), encoding: "utf8", maxBuffer: 64 * 1024 * 1024,
                                           ...(input === undefined ? {} : { input }) });
  return { status: out.error ? null : out.status, stdout: `${out.stdout ?? ""}`, stderr: `${out.stderr ?? ""}${out.error ? out.error.message : ""}` };
}

/** What a failed `aip` said, for an error envelope. */
function said(out, what) {
  return (out.stderr.trim() || out.stdout.trim() || `${what} exited with ${out.status}`).replace(/^aip: /, "");
}

/** What `/console/pass` answers, given how `aip login --pass` ended: `{pass}` when it printed one (and nothing else, on
 *  one line), else `{pass: null, message}` with what it said: nobody signed in, the sign-in ended (`signed out: run
 *  \`aip login\``), or an `aip` too old to know the command. Exported for the launcher's test. */
export function passOf(out) {
  const printed = out.stdout.trim();
  if (out.status === 0 && /^\S+$/.test(printed)) return { pass: printed };
  if (out.status === 2 || out.status === null) {
    return { pass: null, message: `this console's \`aip\` cannot say who is signed in (${said(out, "aip login --pass").split("\n").pop()}); ` +
                                  `signing in to a server with an identity provider needs aip ${PASS_AIP} or newer` };
  }
  return { pass: null, message: said(out, "aip login --pass") };
}

// ------------------------------------------------------------------ the Studio's folders

/** The Studio's workspaces by id. Each is a working directory of its own (`work`), holding the procedure's folder
 *  (`work/<name>`), which `aip compile --stdin` reads beside the source the page sends, which build_procedure and
 *  edit_procedure write (their scripts write what the model answers, under the working directory), and which `aip
 *  publish` uploads. Before each run the folder is copied aside (`undo`, outside `work` so no run reaches it), and
 *  Undo puts the last copy back. All of it lives under one temporary directory that goes when the console
 *  stops. */
const workspaces = new Map();
const WORKSPACE = /^[0-9a-f]{16}$/;
const FILE_PATH = /^(assets|references|scripts)\/(?!.*(^|\/)\.\.?(\/|$))[^\0]+$/;
const NAME = /^[a-z][a-z0-9_]{0,63}$/;
const DOCS = "assets/docs";

function studioRoot(setup) {
  if (!setup.studio) {
    setup.studio = mkdtempSync(path.join(tmpdir(), "aip-studio-"));
    process.on("exit", () => rmSync(setup.studio, { recursive: true, force: true }));
  }
  return setup.studio;
}

/** The bundles the Studio saved, by bundle id: the .rl `aip compile` wrote of the folder as it was saved, so a draft
 *  runs as exactly what the server holds (same id) although the folder changes after. */
const savedBundles = new Map();
const BUNDLE_REF = /^bundle:([0-9a-f]{8,128})$/;

/** What `aip` is given for a reference: a saved draft's .rl for `bundle:<id>`, else the reference as it is. */
function targetOf(ref) {
  const m = BUNDLE_REF.exec(ref);
  if (!m) return ref;
  const file = savedBundles.get(m[1]);
  if (!file || !existsSync(file)) throw new Error(`${ref} is a draft this console did not save; open it in the Studio and save it there to run it`);
  return file;
}

/** The Task_Agent steps a driven run stops at for a person: step names; null when the run is not driven. */
function personOf(person) {
  if (person === undefined || person === null) return null;
  if (!Array.isArray(person)) throw new Error("person is a list of step names");
  for (const n of person) if (typeof n !== "string" || !/^[A-Za-z_][A-Za-z0-9_]{0,63}$/.test(n)) throw new Error(`${JSON.stringify(n)} is not a step name`);
  return person;
}

/** Write a file of the procedure into its folder; a path outside assets/, references/ and scripts/ is refused. */
function writeInto(folder, file) {
  const rel = `${file.path ?? ""}`;
  if (!FILE_PATH.test(rel) || rel.includes("\\")) throw new Error(`${rel} is not a file of a procedure (assets/, references/ or scripts/)`);
  const target = path.join(folder, ...rel.split("/"));
  mkdirSync(path.dirname(target), { recursive: true });
  writeFileSync(target, typeof file.base64 === "string" ? Buffer.from(file.base64, "base64") : `${file.text ?? ""}`);
  if (Number.isInteger(file.mode)) chmodSync(target, file.mode & 0o777);
}

const folderOf = (ws) => path.join(ws.work, ws.name);

function workspaceOf(body) {
  const ws = typeof body.workspace === "string" && WORKSPACE.test(body.workspace) ? workspaces.get(body.workspace) : undefined;
  if (!ws) throw new Error("no such studio workspace; open the procedure in the Studio again");
  return ws;
}

/** The workspace, with the page's source and changed files written into its folder first. */
function writtenWorkspace(body) {
  const ws = workspaceOf(body);
  if (typeof body.source !== "string") throw new Error("source is required");
  const folder = folderOf(ws);
  // Changed files' text: a prompt edited on its form.
  if (body.files && typeof body.files === "object") {
    for (const [rel, text] of Object.entries(body.files)) writeInto(folder, { path: rel, text: `${text}` });
  }
  writeFileSync(path.join(folder, "procedure.aip"), body.source);
  return ws;
}

/** Format the source when it parses, then check it: what the Studio draws. */
function studioCheck(setup, folder, source) {
  const fmt = aip(setup, ["fmt", "--stdin"], source);
  const formatted = fmt.status === 0 ? fmt.stdout : source;
  const out = aip(setup, ["compile", "--check", "--json", "--partial", "--stdin", folder], formatted);
  let report;
  try { report = JSON.parse(out.stdout); } catch { throw new Error(said(out, "aip compile")); }
  return { source: formatted, formatted: fmt.status === 0 && formatted !== source, ok: report.ok === true, bundle_id: report.bundle_id ?? null,
           diagnostics: report.diagnostics ?? [], graph: report.graph ?? null, partial: report.partial === true };
}

/** The text files of a folder under assets/, references/ and scripts/, by path; a file that is not UTF-8 is left out. */
function textFiles(folder) {
  const files = {};
  const walk = (dir, rel) => {
    if (!existsSync(dir)) return;
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const at = rel ? `${rel}/${entry.name}` : entry.name;
      if (entry.name.startsWith(".")) continue;
      if (entry.isDirectory()) walk(path.join(dir, entry.name), at);
      else if (entry.isFile()) {
        const bytes = readFileSync(path.join(dir, entry.name));
        const text = bytes.toString("utf8");
        if (!text.includes("�") && !text.includes("\0")) files[at] = text;
      }
    }
  };
  for (const top of ["assets", "references", "scripts"]) walk(path.join(folder, top), top);
  return files;
}

/** The folder as it is on disk: its procedure.aip checked, its text files, whether there is a run to undo. */
function studioRead(setup, ws) {
  const folder = folderOf(ws);
  const file = path.join(folder, "procedure.aip");
  const source = existsSync(file) ? readFileSync(file, "utf8") : "";
  return { ...studioCheck(setup, folder, source), name: ws.name, files: textFiles(folder), undo: ws.undo.length };
}

/** Keep the folder as it is, for Undo. */
function keep(ws) {
  const copy = `${ws.work}.undo-${ws.undo.length}`;
  rmSync(copy, { recursive: true, force: true });
  cpSync(folderOf(ws), copy, { recursive: true });
  ws.undo.push({ name: ws.name, copy });
}

/** A build is done: the folder takes the name of the procedure it wrote (`result.procedure`, the name in its header),
 *  so a new procedure's placeholder folder becomes `refund_requests/`. Undo puts the old folder back under its old name
 *  (`keep` noted it). A name that is not a procedure's, or a folder of that name already there, leaves it as it is. */
function namedAfter(ws, done) {
  ws.building = false;
  const name = done?.result?.procedure;
  if (typeof name !== "string" || !NAME.test(name) || name === ws.name || existsSync(path.join(ws.work, name))) return;
  renameSync(folderOf(ws), path.join(ws.work, name));
  ws.name = name;
}

/** The documents the person dropped on the chat, as the run's `documents` input: a folder under the working directory. */
function documentsOf(ws) {
  const docs = path.join(folderOf(ws), ...DOCS.split("/"));
  return existsSync(docs) && readdirSync(docs).length > 0 ? `${ws.name}/${DOCS}` : "";
}

// ------------------------------------------------------------------ http

function json(res, status, body) {
  res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
  res.end(JSON.stringify(body));
}

function problem(res, status, kind, message) {
  json(res, status, { error: { kind, message } });
}

async function readJson(req) {
  let text = "";
  for await (const chunk of req) {
    text += chunk;
    if (text.length > 4 * 1024 * 1024) throw new Error("body too large");
  }
  const body = text ? JSON.parse(text) : {};
  if (!body || typeof body !== "object" || Array.isArray(body)) throw new Error("the body must be a JSON object");
  return body;
}

function serveFile(req, res) {
  const url = new URL(req.url, "http://console");
  let rel = decodeURIComponent(url.pathname);
  // What a hosted page finds its server in (`--static`); here it says to ask this process.
  if (rel === `/${HOSTED_CONFIG}`) return json(res, 200, { launcher: true });
  if (rel === "/" || rel === "") rel = "/index.html";
  const file = path.resolve(DIST, "." + rel);
  if (!file.startsWith(DIST + path.sep) || !existsSync(file) || !statSync(file).isFile()) {
    return problem(res, 404, "not_found", `no file ${url.pathname}`);
  }
  const type = TYPES[path.extname(file)] ?? "application/octet-stream";
  res.writeHead(200, { "Content-Type": type, "Cache-Control": file.endsWith("index.html") ? "no-store" : "public, max-age=3600" });
  res.end(readFileSync(file));
}

const RUN_ID = /^[0-9a-zA-Z_-]{4,64}$/;

function handler(setup, port) {
  const hosts = new Set([`localhost:${port}`, `127.0.0.1:${port}`, `[::1]:${port}`]);
  return async (req, res) => {
    // Only pages on this machine: a foreign Host is DNS rebinding, a foreign Origin a cross-site post.
    if (!hosts.has(req.headers.host ?? "")) return problem(res, 403, "forbidden", "the console answers loopback hosts only");
    const url = new URL(req.url, `http://${req.headers.host}`);
    if (!url.pathname.startsWith("/console/")) {
      if (req.method !== "GET" && req.method !== "HEAD") return problem(res, 405, "method_not_allowed", req.method);
      return serveFile(req, res);
    }
    if (req.method === "POST") {
      const origin = req.headers.origin;
      if ((origin && origin !== `http://${req.headers.host}`) || !`${req.headers["content-type"]}`.startsWith("application/json")) {
        return problem(res, 403, "forbidden", "posts come from the console's own page, as JSON");
      }
    }
    try {
      const route = `${req.method} ${url.pathname}`;
      if (route === "GET /console/config") {
        return json(res, 200, { mode: setup.mode, server: setup.server, local: setup.local, folder: setup.folder, workdir: setup.workdir,
                                aip: setup.aipVersion, minimum: MINIMUM_AIP });
      }
      if (route === "GET /console/procedure") {
        const ref = setup.folder ?? url.searchParams.get("ref");
        if (!ref) return problem(res, 400, "invalid_input", "ref is required");
        const out = aip(setup, ["info", setup.folder ? ref : targetOf(ref), "--json"]);
        return out.status === 0 ? json(res, 200, JSON.parse(out.stdout)) : problem(res, 422, "invalid_input", said(out, "aip info"));
      }
      if (route === "GET /console/graph") {
        if (!setup.folder) return problem(res, 404, "not_found", "the graph of a published procedure comes from the server (GET /catalog/{ref}/graph)");
        // Exit 1 with a report is a program with errors: the page shows the diagnostics.
        const out = aip(setup, ["compile", "--check", "--json", setup.folder]);
        let report;
        try { report = JSON.parse(out.stdout); } catch { return problem(res, 422, "invalid_input", said(out, "aip compile")); }
        return json(res, 200, { ok: report.ok === true, bundle_id: report.bundle_id ?? null, diagnostics: report.diagnostics ?? [],
                                graph: report.graph ?? null, source: readFileSync(path.join(setup.folder, "procedure.aip"), "utf8") });
      }
      if (route === "POST /console/run") {
        const body = await readJson(req);
        const ref = setup.folder ?? body.ref;
        if (typeof ref !== "string" || !ref) return problem(res, 400, "invalid_input", "ref is required");
        return stream(res, setup, ["run", setup.folder ? ref : targetOf(ref), "--progress", "--inputs", "-", "--workdir", setup.workdir],
                      body.inputs ?? {}, body.session);
      }
      if (route === "POST /console/agent") {
        const body = await readJson(req);
        const ref = setup.folder ?? body.ref;
        if (typeof ref !== "string" || !ref) return problem(res, 400, "invalid_input", "ref is required");
        // The model answers every pause but those at the person's steps, where the run stops for the page's form.
        const person = personOf(body.person ?? []);
        return stream(res, setup, ["run", setup.folder ? ref : targetOf(ref), "--progress", "--inputs", "-", "--workdir", setup.workdir],
                      body.inputs ?? {}, body.session, body.studio === true ? STUDIO_AGENT : AGENT, undefined, person);
      }
      if (route === "POST /console/resume") {
        const body = await readJson(req);
        if (typeof body.run_id !== "string" || !RUN_ID.test(body.run_id)) return problem(res, 400, "invalid_input", "run_id is required");
        const studio = body.studio === true;
        // With `person`, a driven run goes on driven: the answers in, then the model at every pause until the next
        // person's step. A Studio run is recorded as the studio's.
        const person = personOf(body.person);
        const args = ["resume", body.run_id, "--progress"];
        const answered = body.answers !== undefined && body.answers !== null;
        if (answered) args.push("--answers", "-");
        const ws = studio && typeof body.workspace === "string" && WORKSPACE.test(body.workspace) ? workspaces.get(body.workspace) : undefined;
        return stream(res, setup, args, answered ? body.answers : undefined, body.session, studio ? STUDIO_AGENT : AGENT,
                      ws?.building ? (done) => namedAfter(ws, done) : undefined, person);
      }
      if (route === "POST /console/cancel") {
        const body = await readJson(req);
        const entry = running.get(body.process);
        if (!entry) return problem(res, 404, "not_found", "no running aip with that id");
        kill(entry);
        return json(res, 200, { cancelled: body.process });
      }
      if (route === "GET /console/record") {
        const id = url.searchParams.get("run_id") ?? "";
        if (!RUN_ID.test(id)) return problem(res, 400, "invalid_input", "run_id is required");
        const out = aip(setup, ["runs", id, "--json"]);
        return out.status === 0 ? json(res, 200, JSON.parse(out.stdout)) : problem(res, 404, "not_found", said(out, "aip runs"));
      }
      if (route === "GET /console/runs") {
        const out = aip(setup, ["runs", "--json", "--limit", "200"]);
        if (out.status !== 0) return problem(res, 502, "server", said(out, "aip runs"));
        const runs = JSON.parse(out.stdout);
        return json(res, 200, setup.folder ? runs.filter((r) => r.target === setup.folder) : runs);
      }
      if (route === "POST /console/studio/open") {
        const body = await readJson(req);
        const id = randomBytes(8).toString("hex");
        const name = typeof body.name === "string" && NAME.test(body.name) ? body.name : "new_procedure";
        const ws = { work: path.join(studioRoot(setup), id), name, undo: [] };
        mkdirSync(folderOf(ws), { recursive: true });
        for (const file of Array.isArray(body.files) ? body.files : []) writeInto(folderOf(ws), file);
        workspaces.set(id, ws);
        return json(res, 200, { workspace: id });
      }
      if (route === "POST /console/studio/check") {
        const body = await readJson(req);
        return json(res, 200, studioCheck(setup, folderOf(writtenWorkspace(body)), body.source));
      }
      if (route === "POST /console/studio/read") {
        const body = await readJson(req);
        return json(res, 200, studioRead(setup, workspaceOf(body)));
      }
      if (route === "POST /console/studio/documents") {
        const body = await readJson(req);
        const ws = workspaceOf(body);
        const saved = [];
        for (const doc of Array.isArray(body.documents) ? body.documents : []) {
          // The file's own name, nothing of a path: a document goes into assets/docs/ and nowhere else.
          const name = path.basename(`${doc.name ?? ""}`).replace(/[^A-Za-z0-9._ -]/g, "_").trim();
          if (!name || name.startsWith(".") || typeof doc.base64 !== "string") throw new Error(`${JSON.stringify(doc.name)} is not a document to save`);
          writeInto(folderOf(ws), { path: `${DOCS}/${name}`, base64: doc.base64 });
          saved.push(`${DOCS}/${name}`);
        }
        return json(res, 200, { documents: saved });
      }
      if (route === "POST /console/studio/build" || route === "POST /console/studio/edit") {
        const body = await readJson(req);
        if (setup.mode !== "server") return problem(res, 404, "not_found", "the Studio's chat runs build_procedure and edit_procedure from a server; start the console with --server");
        const ws = typeof body.source === "string" ? writtenWorkspace(body) : workspaceOf(body);
        const build = route.endsWith("/build");
        const text = `${(build ? body.brief : body.instruction) ?? ""}`.trim();
        if (!text) return problem(res, 400, "invalid_input", build ? "a brief is required: describe the procedure" : "an instruction is required: say what to change");
        const title = build && typeof body.title === "string" ? body.title.trim() : "";
        if (/[\0\n]/.test(title) || title.length > 64) return problem(res, 400, "invalid_input", "the name is one short line");
        keep(ws);
        // build_procedure writes into the folder as it is named now (a new procedure's placeholder) and names the
        // procedure itself: `title` when the person gave one, else from the brief's subject. The folder takes that name
        // when the run is done (namedAfter), which may be after the person has answered its questions.
        ws.building = build;
        const inputs = build ? { brief: text, documents: documentsOf(ws), out: ws.name, title }
                             : { folder: ws.name, instruction: text, documents: documentsOf(ws) };
        // Driven: the model answers every pause but build_procedure's ask_user, which is the person's.
        const args = ["run", build ? "build_procedure" : "edit_procedure", "--progress", "--inputs", "-", "--workdir", ws.work];
        return stream(res, setup, args, inputs, body.session, STUDIO_AGENT, build ? (done) => namedAfter(ws, done) : undefined,
                      build ? STUDIO_PERSON : []);
      }
      if (route === "POST /console/studio/undo") {
        const body = await readJson(req);
        const ws = workspaceOf(body);
        const last = ws.undo.pop();
        if (!last) return problem(res, 409, "conflict", "there is no run to undo");
        rmSync(folderOf(ws), { recursive: true, force: true });
        ws.name = last.name;
        ws.building = false;
        renameSync(last.copy, folderOf(ws));
        return json(res, 200, studioRead(setup, ws));
      }
      if (route === "POST /console/studio/save") {
        const body = await readJson(req);
        if (setup.mode !== "server") return problem(res, 404, "not_found", "the Studio saves to a server; start the console with --server");
        const folder = folderOf(writtenWorkspace(body));
        // Only what compiles is saved: the source as the check formats it, which is what the page shows.
        const checked = studioCheck(setup, folder, body.source);
        if (!checked.ok) return problem(res, 422, "compile_error", `it does not compile: ${checked.diagnostics.filter((d) => d.severity === "error").map((d) => d.message).join("; ")}`);
        writeFileSync(path.join(folder, "procedure.aip"), checked.source);
        const out = aip(setup, ["publish", folder, "--json", ...(body.publish ? [] : ["--draft"])]);
        if (out.status !== 0) return problem(res, 502, "server", said(out, "aip publish"));
        const published = JSON.parse(out.stdout);
        // The bundle as saved, for the Run button: the same folder compiles to the same id, and a run of the .rl is
        // recorded against the draft the server now holds.
        if (typeof published.bundle_id === "string" && /^[0-9a-f]{8,128}$/.test(published.bundle_id)) {
          const file = path.join(studioRoot(setup), "bundles", `${published.bundle_id}.rl`);
          mkdirSync(path.dirname(file), { recursive: true });
          if (!existsSync(file) && aip(setup, ["compile", folder, "-o", file]).status !== 0) rmSync(file, { force: true });
          if (existsSync(file)) savedBundles.set(published.bundle_id, file);
        }
        return json(res, 200, { ...published, source: checked.source, runnable: savedBundles.has(published.bundle_id) });
      }
      if (route === "GET /console/settings") {
        return json(res, 200, parseModels(aip(setup, ["config"]).stdout));
      }
      if (route === "POST /console/settings") {
        const body = await readJson(req);
        // The chat model is `aip config agent`'s; the decision model is `aip config`'s own flags.
        const commands = [
          [["config", "agent"], { agent_model_uri: "--model-uri", agent_model_name: "--model-name", agent_model_key: "--model-key" }],
          [["config"], { decision_model: "--decision-model", decision_model_key: "--decision-model-key" }],
        ];
        const runs = [];
        for (const [command, flags] of commands) {
          const args = [...command];
          for (const [field, flag] of Object.entries(flags)) {
            const value = body[field];
            if (value === undefined || value === null) continue;
            if (typeof value !== "string" || /[\0\n]/.test(value) || value.length > 4096) return problem(res, 400, "invalid_input", `${field} must be one line of text`);
            args.push(`${flag}=${value.trim()}`);
          }
          if (args.length > command.length) runs.push([command, args]);
        }
        for (const [command, args] of runs) {
          const out = aip(setup, args);
          if (out.status !== 0) return problem(res, 422, "invalid_input", said(out, `aip ${command.join(" ")}`));
        }
        return json(res, 200, parseModels(aip(setup, ["config"]).stdout));
      }
      if (route === "GET /console/pass") {
        if (setup.mode !== "server") return problem(res, 404, "not_found", "a folder has no server to sign in to");
        return json(res, 200, passOf(aip(setup, ["login", "--pass"])));
      }
      if (route === "POST /console/wake") {
        if (!setup.local) return problem(res, 404, "not_found", "the console's server is not a local one");
        // Any command that asks the server something starts it when nothing answers (aip docs/server-design.md).
        const out = aip(setup, ["list"]);
        return out.status === 0 ? json(res, 200, { awake: true }) : problem(res, 502, "server", said(out, "aip list"));
      }
      return problem(res, 404, "not_found", `no endpoint ${route}`);
    } catch (e) {
      return problem(res, 400, "invalid_input", e instanceof Error ? e.message : String(e));
    }
  };
}

// ------------------------------------------------------------------ the hosted page

/** The file a hosted page reads at its start, beside index.html. */
export const HOSTED_CONFIG = "console.json";

/** What `--static` writes in it: `{server}`, the AIP server as the page will call it. An http(s) address, a path on
 *  the page's own host (`/api`), or "" for that host itself; `{problem}` for anything else. */
export function hostedConfig(server) {
  const given = (server ?? "").trim();
  if (given === "" || given === "/") return { server: "" };
  if (given.startsWith("/") && !given.startsWith("//")) return { server: given.replace(/\/+$/, "") };
  let url = null;
  try { url = new URL(given); } catch { /* not an address */ }
  if (url === null || (url.protocol !== "http:" && url.protocol !== "https:")) {
    return { problem: `--server ${given} is not an http(s) address or a path on the page's own host (such as /api)` };
  }
  return { server: given.replace(/\/+$/, "") };
}

/** `--static DIR`: the built page and its console.json, written into DIR. */
function writeStatic(dir, server) {
  const config = hostedConfig(server);
  if (config.problem) fail(config.problem);
  if (existsSync(dir) && !statSync(dir).isDirectory()) fail(`--static ${dir} is not a directory`);
  mkdirSync(dir, { recursive: true });
  cpSync(DIST, dir, { recursive: true });
  writeFileSync(path.join(dir, HOSTED_CONFIG), JSON.stringify(config, null, 2) + "\n");
  console.log(`aip-console: the hosted, read-only console is in ${dir}; its ${HOSTED_CONFIG} names ` +
              `${config.server === "" ? "the page's own address as the AIP server" : `the AIP server ${config.server}`}`);
}

// ------------------------------------------------------------------ main

function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.static !== undefined) {
    if (args.target !== undefined) fail("--static writes the console for a server; a FOLDER has none");
    if (!existsSync(path.join(DIST, "index.html"))) {
      console.error(`aip-console: no built page at ${DIST}; run \`npm run build\` in the console's folder`);
      process.exit(1);
    }
    writeStatic(args.static, args.server);
    return;
  }
  const aipVersion = checkAip(args.aip);
  if (aipVersion.problem) {
    console.error(aipVersion.problem);
    process.exit(1);
  }
  if (!existsSync(path.join(DIST, "index.html"))) {
    console.error(`aip-console: no built page at ${DIST}; run \`npm run build\` in the console's folder`);
    process.exit(1);
  }

  let mode, server = null, local = false, folder = null;
  if (args.server !== undefined && args.target !== undefined) fail("give --server or a FOLDER, not both");
  if (args.target !== undefined) {
    if (!existsSync(args.target)) fail(`${args.target} does not exist`);
    folder = realpathSync(path.resolve(args.target));
    if (!existsSync(path.join(folder, "procedure.aip"))) fail(`${args.target} is not a program directory (no procedure.aip)`);
    mode = "folder";
  } else {
    const found = args.server === undefined || args.server === "local" ? configuredServer(args.aip) : { server: args.server, local: false };
    if (args.server === "local" && !found.local) fail("`aip config` does not name a local server; run `aip config server local` first");
    server = found.server;
    local = found.local;
    if (!server) fail("no server: pass --server URL or a program FOLDER, or set one with `aip config server local` (or `aip config server URL`)");
    server = server.replace(/\/+$/, "");
    mode = "server";
  }
  if (!existsSync(args.workdir) || !statSync(args.workdir).isDirectory()) fail(`--workdir ${args.workdir} is not a directory`);

  // What the CLI records on: the console's server (`local` by name, so the CLI starts it when it has
  // stopped), and nothing in folder mode.
  const env = { ...process.env, AIP_SERVER: mode === "folder" ? "none" : local ? "local" : server };
  // `aip` runs from an empty directory, never the workdir: `aip run billing_support` runs ./billing_support when
  // that path exists, so a folder of the name in the workdir would turn a served run into a local one. The
  // workdir reaches the run as `--workdir` (AIP_WORKDIR for its scripts).
  const cwd = mkdtempSync(path.join(tmpdir(), "aip-console-"));
  process.on("exit", () => rmSync(cwd, { recursive: true, force: true }));
  const setup = { mode, server, local, folder, workdir: path.resolve(args.workdir), cwd, aip: args.aip, aipVersion, env };
  // A local server that has stopped is started before the page asks it anything.
  if (local) aip(setup, ["list"]);

  const http = createServer();
  // Loopback only: the page can start runs on this machine.
  http.listen(args.port, "127.0.0.1", () => {
    const port = http.address().port;
    http.on("request", handler(setup, port));
    console.log(`aip-console: http://localhost:${port}/  (${mode === "folder" ? `folder ${folder}` : `server ${server}${local ? " (local)" : ""}`}; ` +
                `aip ${aipVersion.version}; workdir ${args.workdir})`);
  });
  const stop = () => {
    for (const entry of running.values()) kill(entry);
    http.close();
    process.exit(0);
  };
  process.on("SIGINT", stop);
  process.on("SIGTERM", stop);
}

// Run when executed (also through npm's bin symlinks), not when a test imports the version helpers.
if (process.argv[1] && realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url))) main();

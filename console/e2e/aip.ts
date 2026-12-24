import { execFileSync } from "node:child_process";
import path from "node:path";

// Everything the e2e run uses lives under .aip-e2e/, written fresh by e2e/prepare.mjs.
export const E2E = path.resolve(import.meta.dirname, "..", ".aip-e2e");

export const AIP_PORT = Number(process.env.AIP_E2E_PORT ?? 8765);
export const MODEL_PORT = Number(process.env.MODEL_E2E_PORT ?? 8766);
export const AGENT_MODEL_PORT = Number(process.env.AGENT_MODEL_E2E_PORT ?? 8767);
export const CONSOLE_PORT = Number(process.env.CONSOLE_E2E_PORT ?? 5174);
export const FOLDER_PORT = Number(process.env.FOLDER_E2E_PORT ?? 5175);
/** The server with an identity provider (aip#55), the stand-in provider it trusts (the aip repo's tests/provider.py,
 *  run as a process) and the console against that server: access.spec.ts. */
export const PROVIDER_PORT = Number(process.env.PROVIDER_E2E_PORT ?? 8768);
export const ACCESS_AIP_PORT = Number(process.env.ACCESS_AIP_E2E_PORT ?? 8769);
export const ACCESS_CONSOLE_PORT = Number(process.env.ACCESS_CONSOLE_E2E_PORT ?? 5176);
export const SERVER = `http://localhost:${AIP_PORT}`;
export const MODEL = `http://127.0.0.1:${MODEL_PORT}`;
/** The stand-in chat model `aip agent --answer` asks (e2e/agent.mjs) when the console drives a run, which answers
 *  build_procedure's and edit_procedure's tasks from a script: configured as `stand-in-1`, it reports itself as `stand-in-1-snapshot` in each reply. */
export const AGENT_MODEL = `http://127.0.0.1:${AGENT_MODEL_PORT}/v1`;
export const AGENT_MODEL_NAME = "stand-in-1";
export const AGENT_MODEL_REPORTED = "stand-in-1-snapshot";

/** The aip repo this console is run against: the repository it lives in. */
export const AIP_REPO = path.resolve(process.env.AIP_REPO ?? path.join(import.meta.dirname, "..", ".."));

/** The `aip` the consoles find first on their PATH: the repo's CLI behind `uv run`. */
export const BIN = path.join(E2E, "bin");

/** The published procedures, by the name each `Procedure` line gives. */
export const AGENT = "billing_support_agent";     // `triage` is a Task_Agent: no decision model needed
export const BILLING = "billing_support";         // `triage` is a Decide: the e2e model answers
export const FIXED = "fixed_policy";              // a Loop Until with a cap
export const DYNAMIC = "dynamic_policy";          // a For inside the Loop, its passes one batched model call
export const TRIAGE = "ticket_triage";            // a For whose passes pause together

/** The two revisions of billing_support_agent (v2 changes one policy line), the folder the folder console runs
 *  (v1), and a reworded copy that is never published: its runs are a draft's. */
export const FIRST_REVISION_DIR = path.join(E2E, "v1", "billing-support-agent");
export const SECOND_REVISION_DIR = path.join(E2E, "v2", "billing-support-agent");
export const DRAFT_DIR = path.join(E2E, "draft", "billing-support-agent");
export const CHANGED_FILE = "assets/policy.md";
export const OLD_LINE = "- Refunds for other reasons are honored within 30 days of purchase.";
export const NEW_LINE = "- Refunds for other reasons are honored within 45 days of purchase.";

export const folderOf = (example: string) => path.join(E2E, example);

/** The server's store, and the consoles' working directories. */
export const STORE = path.join(E2E, "store", "store.rl");
export const WORKDIR = path.join(E2E, "work");
export const FOLDER_WORKDIR = path.join(E2E, "work-folder");

/** The CLI's environment in the e2e run: its own run files and bundle cache, no client config, the e2e decision
 *  model (e2e/model.mjs), which answers from marks in the text it is given, and the stand-in chat model for
 *  `aip config agent` (e2e/agent.mjs) in place of any this machine's shell names. The server is set per call. */
export const CLI_ENV = {
  PATH: `${BIN}:${process.env.PATH}`,
  AIP_HOME: path.join(E2E, "home"),
  AIP_CONFIG: path.join(E2E, "no-config.json"),
  AIP_DECISION_MODEL: MODEL,
  AIP_DECISION_MODEL_KEY: "e2e",
  AIP_AGENT_MODEL_URI: AGENT_MODEL,
  AIP_AGENT_MODEL_KEY: "e2e",
  AIP_AGENT_MODEL_NAME: AGENT_MODEL_NAME,
};

/** `aip <args>` against the e2e server, as the specs' own client (publishing, making runs for history), from the
 *  console's working directory so the scripts' files stay out of the repo. `agent` and `session` are who it says it is. */
export function aip(args: string[], input?: unknown, who: { agent?: string; session?: string } = {}): string {
  try {
    return execFileSync(path.join(BIN, "aip"), args, {
      cwd: WORKDIR,
      env: { ...process.env, ...CLI_ENV, AIP_SERVER: SERVER, AIP_AGENT: who.agent ?? "e2e", ...(who.session ? { AIP_SESSION: who.session } : {}) },
      input: input === undefined ? undefined : JSON.stringify(input),
      encoding: "utf8",
    });
  } catch (e) {
    const out = e as { stdout?: string; status?: number };
    if (out.stdout && out.status === 1) return out.stdout;   // an error object: the caller reads it
    throw e;
  }
}

// ------------------------------------------------------------------ the server with an identity provider

/** The provider's address, as its passes name it and the server's `[access] issuer` has it. */
export const ISSUER = `http://127.0.0.1:${PROVIDER_PORT}`;
export const AUDIENCE = "aip";
export const ACCESS_SERVER = `http://localhost:${ACCESS_AIP_PORT}`;
export const ACCESS_STORE = path.join(E2E, "access-store", "store.rl");
/** The server's config, with `[access]` (e2e/prepare.mjs writes it from AIP_E2E_ISSUER and AIP_E2E_AUDIENCE). */
export const ACCESS_SERVER_CONFIG = path.join(E2E, "access-server.toml");
export const ACCESS_WORKDIR = path.join(E2E, "work-access");

/** Who the provider knows. `zach` runs the lending team's procedures and nothing else, and is who every device code
 *  is approved as, so `aip login` signs in as zach at once; `robot` is a service account that publishes. Its secret
 *  is the stand-in provider's, made up here: nothing real accepts it. */
export const RUNNER = "zach";
export const RUNNER_ROLES = ["aip:run:lending_*"];
export const PUBLISHER = { id: "robot", secret: "its-secret", roles: ["aip:publish"] };
/** Who signs in on the hosted page, through the provider's own sign-in page (hosted.spec.ts): `ana` reads the lending
 *  team's procedures and every run of them, and `tim` is a runner whose passes last a few seconds, so one runs out
 *  while the page is open. */
export const READER = "ana";
export const READER_ROLES = ["aip:audit:lending_*", "aip:run:lending_*"];     // in the order the server lists them
export const SHORT = "tim";
export const SHORT_ROLES = ["aip:run:lending_*"];
export const SHORT_LIFETIME = 4;

/** Two teams' procedures, by name: the lending team's, which zach may run, and one of HR's, which zach may not see. */
export const LENDING = ["lending_loan_review", "lending_refund"];
export const HR = "hr_onboarding";
export const BUILTINS = ["assist", "build_procedure", "edit_procedure", "make_procedure"];
export const teamFolder = (name: string) => path.join(E2E, "teams", name);
/** A second revision of one of the lending team's (one line of its policy changed), for the diff. */
export const REVISED = "lending_refund";
export const REVISED_DIR = path.join(E2E, "teams-v2", REVISED);
export const REVISED_FILE = "assets/policy.md";
export const REVISED_OLD_LINE = "4. Under 300 words.";
export const REVISED_NEW_LINE = "4. Under 250 words.";

/** The CLI's environment at the console that faces the server with the identity provider: its own config file, which is
 *  where `aip login` keeps the sign-in (and which starts out absent: nobody signed in), and its own run files. */
export const ACCESS_CLI_ENV = {
  ...CLI_ENV,
  AIP_HOME: path.join(E2E, "home-access"),
  AIP_CONFIG: path.join(E2E, "access-config.json"),
};

/** `aip <args>` against the server with the identity provider: as whoever is signed in at that console (`aip login`,
 *  `aip logout`), or with `account`, as that service account and nothing kept. Stdout; a failure throws with stderr. */
export function accessAip(args: string[], account?: { id: string; secret: string }): string {
  return execFileSync(path.join(BIN, "aip"), args, {
    cwd: ACCESS_WORKDIR,
    env: { ...process.env, ...ACCESS_CLI_ENV, AIP_SERVER: ACCESS_SERVER, AIP_AGENT: "e2e",
           ...(account ? { AIP_CLIENT_ID: account.id, AIP_CLIENT_SECRET: account.secret, AIP_CONFIG: path.join(E2E, "no-config.json") } : {}) },
    encoding: "utf8",
  });
}

/** `aip <args>` against the server with the identity provider as zach, signed in with a config file of its own
 *  (the provider approves every device code as zach), so the sign-in at the console of access.spec.ts is not touched:
 *  hosted.spec.ts makes the runs its reader reads with it. */
export function runnerAip(args: string[], input?: unknown): string {
  return execFileSync(path.join(BIN, "aip"), args, {
    cwd: path.join(E2E, "work-runner"),
    env: { ...process.env, ...CLI_ENV, AIP_HOME: path.join(E2E, "home-runner"), AIP_CONFIG: path.join(E2E, "runner-config.json"),
           AIP_SERVER: ACCESS_SERVER, AIP_AGENT: "e2e" },
    input: input === undefined ? undefined : JSON.stringify(input),
    encoding: "utf8",
  });
}

// ------------------------------------------------------------------ the hosted, read-only console (aip#35)

/** A server with tokens that asks loopback callers for one too, as a server off this machine would, and the hosted
 *  console: the folder `aip-console --static` writes, served by a plain web server (e2e/static.mjs) under a path
 *  of its own, with no launcher. hosted.spec.ts. */
export const HOSTED_AIP_PORT = Number(process.env.HOSTED_AIP_E2E_PORT ?? 8770);
export const HOSTED_CONSOLE_PORT = Number(process.env.HOSTED_CONSOLE_E2E_PORT ?? 5177);
export const HOSTED_SERVER = `http://localhost:${HOSTED_AIP_PORT}`;
export const HOSTED_STORE = path.join(E2E, "hosted-store", "store.rl");
/** The server's config, with its tokens (e2e/prepare.mjs writes it). */
export const HOSTED_SERVER_CONFIG = path.join(E2E, "hosted-server.toml");
export const HOSTED_WORKDIR = path.join(E2E, "work-hosted");
/** The static folder, and the path the web server puts it under. */
export const HOSTED_DIR = path.join(E2E, "hosted");
export const HOSTED_PATH = "/team/console/";
/** The hosted page's address: what it sends the identity provider as its redirect address, and so what is
 *  registered there (aip#55). */
export const HOSTED_PAGE = `http://localhost:${HOSTED_CONSOLE_PORT}${HOSTED_PATH}`;

/** The server's tokens, made up here and repeated in e2e/prepare.mjs: zach's, which may do everything, and the
 *  read-only one, which has no name. Nothing real accepts them. */
export const HOSTED_TOKEN = "e2e-token-of-zach";
export const HOSTED_READ_TOKEN = "e2e-token-read-only";
export const HOSTED_USER = "zach";

/** `aip <args>` against the server with tokens, as zach: the one JSON object or the text it prints. */
export function hostedAip(args: string[], input?: unknown): string {
  return execFileSync(path.join(BIN, "aip"), args, {
    cwd: HOSTED_WORKDIR,
    env: { ...process.env, ...CLI_ENV, AIP_HOME: path.join(E2E, "home-hosted"), AIP_SERVER: HOSTED_SERVER, AIP_TOKEN: HOSTED_TOKEN, AIP_AGENT: "e2e" },
    input: input === undefined ? undefined : JSON.stringify(input),
    encoding: "utf8",
  });
}

type Json = Record<string, unknown>;

/** `aip run <target>` with the inputs on stdin: the one JSON object it prints. */
export function run(target: string, inputs: Json, who: { agent?: string; session?: string } = {}): Json {
  return JSON.parse(aip(["run", target, "--inputs", "-", "--workdir", WORKDIR], inputs, who)) as Json;
}

/** `aip resume <run id>` with the answers on stdin (none: retry the failed step): the one JSON object it prints. `work`
 *  is what the answering agent reports it spent (`--work`). */
export function resume(runId: string, answers?: unknown, who: { agent?: string; session?: string } = {}, work?: Json): Json {
  const args = answers === undefined ? ["resume", runId] : ["resume", runId, "--answers", "-"];
  if (work !== undefined) args.push("--work", JSON.stringify(work));
  return JSON.parse(aip(args, answers, who)) as Json;
}

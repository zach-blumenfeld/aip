import { defineConfig } from "@playwright/test";
import {
  ACCESS_AIP_PORT, ACCESS_CLI_ENV, ACCESS_CONSOLE_PORT, ACCESS_SERVER, ACCESS_SERVER_CONFIG, ACCESS_STORE, ACCESS_WORKDIR, AGENT_MODEL,
  AGENT_MODEL_PORT, AIP_PORT, AIP_REPO, AUDIENCE, CLI_ENV, CONSOLE_PORT, FIRST_REVISION_DIR, FOLDER_PORT, FOLDER_WORKDIR, HOSTED_AIP_PORT,
  HOSTED_CONSOLE_PORT, HOSTED_DIR, HOSTED_PAGE, HOSTED_PATH, HOSTED_SERVER, HOSTED_SERVER_CONFIG, HOSTED_STORE, ISSUER, MODEL, MODEL_PORT,
  PROVIDER_PORT, PUBLISHER, READER, READER_ROLES, RUNNER, RUNNER_ROLES, SERVER, SHORT, SHORT_LIFETIME, SHORT_ROLES, STORE, WORKDIR,
} from "./e2e/aip";

// Ten processes, started in order:
//   1. e2e/model.mjs, a decision model with the TypeSafe API shape that answers from marks in the text, and
//      e2e/agent.mjs, a stand-in chat model for `aip agent --answer` (Chat Completions) that answers the console's
//      driven runs (the Studio's, the Run button's) from a script
//   2. e2e/prepare.mjs writes a fresh .aip-e2e/, the bundle is built, and `aip server` from this repository
//      (AIP_REPO, default `..`) starts on a Relate store under .aip-e2e/store
//   3. the console against that server (bin/aip-console.mjs --server), the way `npx aip-console` runs it
//   4. the console in folder mode, over the first revision's folder, with no server
//   5. a stand-in identity provider (the aip repo's tests/provider.py), a second `aip server` whose config names
//      it (`[access]`: every call needs a pass the provider signed, and roles decide it), and a console against
//      that server, whose `aip` has a config file of its own for `aip login` to keep the sign-in in (aip#55)
//   6. a third `aip server`, with tokens, which asks loopback callers for one too, and the hosted, read-only console
//      (aip#35): the folder `aip-console --static` writes from the page (2) built, served by a plain web server
//      (e2e/static.mjs) under a path of its own, with no launcher behind it. hosted.spec.ts also points that page
//      at the server of (5), where it signs in through the provider's own sign-in page (aip#55)
// Global setup then publishes the procedures. The `console` project runs every spec but folder.spec.ts,
// access.spec.ts and hosted.spec.ts against (3); the `folder` project runs folder.spec.ts against (4); the `access`
// project runs access.spec.ts against (5); the `hosted` project runs hosted.spec.ts against (6).
//
// The server also reads a config file beside the client's (AIP_CONFIG moves both) and the environment;
// the specs assume a server with no tokens, so neither may leak in from this machine.
const isolated = { AIP_CONFIG: CLI_ENV.AIP_CONFIG, AIP_SERVER_CONFIG: "" };

export default defineConfig({
  testDir: "e2e",
  globalSetup: "./e2e/global-setup.ts",
  timeout: 90_000,
  // The specs share one server and one working directory: a run made by one is in another's history.
  workers: 1,
  // PLAYWRIGHT_CHANNEL=chrome drives an installed Google Chrome instead of the
  // downloaded Chromium (handy offline or before `npx playwright install`).
  use: {
    trace: "retain-on-failure",
    channel: process.env.PLAYWRIGHT_CHANNEL,
  },
  projects: [
    { name: "console", testIgnore: /(folder|access|hosted)\.spec\.ts/, use: { baseURL: `http://localhost:${CONSOLE_PORT}/` } },
    { name: "folder", testMatch: /folder\.spec\.ts/, use: { baseURL: `http://localhost:${FOLDER_PORT}/` } },
    { name: "access", testMatch: /access\.spec\.ts/, use: { baseURL: `http://localhost:${ACCESS_CONSOLE_PORT}/` } },
    { name: "hosted", testMatch: /hosted\.spec\.ts/, use: { baseURL: `http://localhost:${HOSTED_CONSOLE_PORT}${HOSTED_PATH}` } },
  ],
  // In CI the list is the log a reader opens, and the annotations mark the failures on the commit.
  reporter: process.env.CI ? [["list"], ["github"]] : "list",
  webServer: [
    {
      command: `node e2e/model.mjs ${MODEL_PORT}`,
      url: `${MODEL}/v1/models`,
      reuseExistingServer: false,
      stdout: "pipe",
    },
    {
      command: `node e2e/agent.mjs ${AGENT_MODEL_PORT}`,
      url: `${AGENT_MODEL}/models`,
      reuseExistingServer: false,
      stdout: "pipe",
    },
    {
      command: `node e2e/prepare.mjs && npm run build && ` +
        `uv run --project "${AIP_REPO}" aip server --backend relate --path "${STORE}" --port ${AIP_PORT}`,
      env: { ...isolated, AIP_E2E_ISSUER: ISSUER, AIP_E2E_AUDIENCE: AUDIENCE },
      url: `${SERVER}/health`,
      reuseExistingServer: false,
      stdout: "pipe",
      timeout: 180_000,
    },
    {
      command: `node bin/aip-console.mjs --server ${SERVER} --port ${CONSOLE_PORT} --workdir "${WORKDIR}"`,
      env: CLI_ENV,
      url: `http://localhost:${CONSOLE_PORT}/console/config`,
      reuseExistingServer: false,
      stdout: "pipe",
    },
    {
      command: `node bin/aip-console.mjs "${FIRST_REVISION_DIR}" --port ${FOLDER_PORT} --workdir "${FOLDER_WORKDIR}"`,
      env: CLI_ENV,
      url: `http://localhost:${FOLDER_PORT}/console/config`,
      reuseExistingServer: false,
      stdout: "pipe",
    },
    {
      // Every device code is approved as the runner, so `aip login` in a spec signs in at once. The hosted page signs
      // in through the provider's page instead, which sends the browser back to the page's address and nowhere else:
      // as the reader, or as someone whose passes run out in seconds.
      command: `uv run --project "${AIP_REPO}" python "${AIP_REPO}/tests/provider.py" --port ${PROVIDER_PORT} --audience ${AUDIENCE} ` +
        `--user "${RUNNER}=${RUNNER_ROLES.join(",")}" --client "${PUBLISHER.id}:${PUBLISHER.secret}=${PUBLISHER.roles.join(",")}" --approve ${RUNNER} ` +
        `--user "${READER}=${READER_ROLES.join(",")}" --user "${SHORT}=${SHORT_ROLES.join(",")}" --lifetime-of ${SHORT}=${SHORT_LIFETIME} ` +
        `--redirect ${HOSTED_PAGE}`,
      url: `${ISSUER}/.well-known/openid-configuration`,
      reuseExistingServer: false,
      stdout: "pipe",
      timeout: 120_000,
    },
    {
      // Started after (2), whose prepare.mjs wrote the config.
      command: `uv run --project "${AIP_REPO}" aip server --backend relate --path "${ACCESS_STORE}" --port ${ACCESS_AIP_PORT}`,
      env: { AIP_CONFIG: CLI_ENV.AIP_CONFIG, AIP_SERVER_CONFIG: ACCESS_SERVER_CONFIG },
      url: `${ACCESS_SERVER}/health`,
      reuseExistingServer: false,
      stdout: "pipe",
      timeout: 120_000,
    },
    {
      command: `node bin/aip-console.mjs --server ${ACCESS_SERVER} --port ${ACCESS_CONSOLE_PORT} --workdir "${ACCESS_WORKDIR}"`,
      env: ACCESS_CLI_ENV,
      url: `http://localhost:${ACCESS_CONSOLE_PORT}/console/config`,
      reuseExistingServer: false,
      stdout: "pipe",
    },
    {
      // Started after (2), whose prepare.mjs wrote the config with the tokens.
      command: `uv run --project "${AIP_REPO}" aip server --backend relate --path "${HOSTED_STORE}" --port ${HOSTED_AIP_PORT}`,
      env: { AIP_CONFIG: CLI_ENV.AIP_CONFIG, AIP_SERVER_CONFIG: HOSTED_SERVER_CONFIG },
      url: `${HOSTED_SERVER}/health`,
      reuseExistingServer: false,
      stdout: "pipe",
      timeout: 120_000,
    },
    {
      // The page (2) built, as static files with a console.json naming that server: what a team's web server hosts.
      command: `node bin/aip-console.mjs --static "${HOSTED_DIR}" --server ${HOSTED_SERVER} && ` +
        `node e2e/static.mjs "${HOSTED_DIR}" ${HOSTED_CONSOLE_PORT} ${HOSTED_PATH}`,
      url: `http://localhost:${HOSTED_CONSOLE_PORT}${HOSTED_PATH}console.json`,
      reuseExistingServer: false,
      stdout: "pipe",
    },
  ],
});

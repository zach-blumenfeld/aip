import {
  AGENT, BILLING, DYNAMIC, FIRST_REVISION_DIR, FIXED, HR, LENDING, PUBLISHER, REVISED, REVISED_DIR, SECOND_REVISION_DIR, TRIAGE, accessAip, aip,
  folderOf, hostedAip, teamFolder,
} from "./aip";

// Runs after Playwright has started the servers (and e2e/prepare.mjs has written the folders). Publishing
// merges a bundle by its id, so the same folder always lands on the same revision: v1 then v2 fixes which
// revision of billing_support_agent is the latest.
export default async function globalSetup(): Promise<void> {
  const publish = (folder: string, expected: string) => {
    const out = aip(["publish", folder]).trim();
    if (!out.startsWith(expected)) throw new Error(`publishing ${folder} should have printed ${expected}…, and printed:\n${out}`);
  };
  publish(FIRST_REVISION_DIR, `${AGENT}@1`);
  publish(SECOND_REVISION_DIR, `${AGENT}@2`);
  publish(folderOf("billing-support"), `${BILLING}@1`);
  publish(folderOf("fixed-policy"), `${FIXED}@1`);
  publish(folderOf("dynamic-policy"), `${DYNAMIC}@1`);
  publish(folderOf("ticket-triage"), `${TRIAGE}@1`);

  // The server with an identity provider: a service account that may publish puts two teams' procedures there.
  // Nobody is signed in at its console yet (access.spec.ts starts there).
  for (const name of [...LENDING, HR]) {
    const out = accessAip(["publish", teamFolder(name)], PUBLISHER).trim();
    if (!out.startsWith(`${name}@1`)) throw new Error(`publishing ${name} as the service account should have printed ${name}@1…, and printed:\n${out}`);
  }
  // One of them has a second revision, which the hosted page's reader compares with the first.
  const revised = accessAip(["publish", REVISED_DIR], PUBLISHER).trim();
  if (!revised.startsWith(`${REVISED}@2`)) throw new Error(`publishing ${REVISED_DIR} as the service account should have printed ${REVISED}@2…, and printed:\n${revised}`);

  // The server with tokens, which the hosted console reads: zach's token publishes a procedure with two revisions.
  for (const [folder, expected] of [[FIRST_REVISION_DIR, `${AGENT}@1`], [SECOND_REVISION_DIR, `${AGENT}@2`]]) {
    const out = hostedAip(["publish", folder]).trim();
    if (!out.startsWith(expected)) throw new Error(`publishing ${folder} with zach's token should have printed ${expected}…, and printed:\n${out}`);
  }
}

// What a hosted page makes of the server its console.json names (src/api/console.ts).
import assert from "node:assert/strict";
import { test } from "node:test";
import { HOSTED_CONFIG, hostedServer } from "../src/api/console.ts";

const PAGE = "https://team.example.com/console/";

test("the server of console.json: an address as it is, a path on the page's host, or the page's host itself", () => {
  assert.equal(HOSTED_CONFIG, "console.json");
  assert.equal(hostedServer("https://aip.example.com", PAGE), "https://aip.example.com");
  assert.equal(hostedServer("https://aip.example.com/", PAGE), "https://aip.example.com");
  assert.equal(hostedServer("https://example.com/aip/", PAGE), "https://example.com/aip");
  assert.equal(hostedServer("/api", PAGE), "https://team.example.com/api");
  assert.equal(hostedServer("", PAGE), "https://team.example.com");
  assert.throws(() => hostedServer("http://", PAGE));
});

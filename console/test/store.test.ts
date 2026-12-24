// Where the server says its store is (src/api/store.ts), in the words `aip config` prints.
import assert from "node:assert/strict";
import { test } from "node:test";
import { STORE_UNSAID, storeText } from "../src/api/store.ts";

const about = { aip: "0.10.0", language: "0.9", local: false };

test("the store as the server's /health names it: a Relate file, or a Neo4j address", () => {
  assert.equal(storeText({ ...about, backend: "relate", store: "/srv/aip/store.rl" }), "relate file /srv/aip/store.rl");
  assert.equal(storeText({ ...about, backend: "relate", store: ":memory:" }), "relate, in memory");
  assert.equal(storeText({ ...about, backend: "neo4j", store: "bolt://127.0.0.1:7695" }), "neo4j at bolt://127.0.0.1:7695");
  assert.equal(storeText({ ...about, backend: "neo4j", store: "neo4j+s://x.databases.neo4j.io, database lending" }),
               "neo4j at neo4j+s://x.databases.neo4j.io, database lending");
});

test("a server that does not say (an older one, or a caller who may not read) names no store", () => {
  assert.equal(storeText({ ...about, backend: "relate" }), null);
  assert.equal(storeText({ ...about, backend: "neo4j", store: "" }), null);
  assert.equal(storeText(null), null);
  assert.match(STORE_UNSAID, /older than aip 0\.10\.0, or you may not read there/);
});

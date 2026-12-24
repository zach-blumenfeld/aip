// Where the server keeps its catalog and its runs, in words (aip docs/server-design.md, "The HTTP API").
//
// `GET /health` says `store` to a caller who may read there: the Relate file's path, or the Neo4j address, never
// its user or password. The words are the ones `aip config` and the server's startup line print for it. No DOM.
import type { Health } from "./types.ts";

/** `relate file /srv/aip/store.rl`, `neo4j at bolt://127.0.0.1:7687`; null when the server does not say. */
export function storeText(health: Health | null): string | null {
  const store = health?.store;
  if (typeof store !== "string" || store === "") return null;
  if (health?.backend === "relate") return store === ":memory:" ? "relate, in memory" : `relate file ${store}`;
  return `${health?.backend || "a store"} at ${store}`;
}

/** Why a server that answered names no store. */
export const STORE_UNSAID = "the server does not say: it is older than aip 0.10.0, or you may not read there";

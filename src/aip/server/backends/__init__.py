"""The stores `aip server` runs on: `relate` (one file, the default) and `neo4j`. Each supplies the `Graph`
adapter that `aip.server.store` runs its Cypher through, and a backend object with the `.store`.

Each backend also says where its store is, `location`: the Relate file's absolute path, or the Neo4j
address without the user or the password. `GET /health` hands that string out as `store`, and
`described` puts it in words, the ones the server's startup line and `aip config` print.
"""

MEMORY = ":memory:"


def described(kind: str | None, location: str) -> str:
    """Where a store is, in words: `relate file /srv/aip/store.rl`, `neo4j at bolt://127.0.0.1:7687`."""
    if kind == "relate":
        return "relate, in memory" if location == MEMORY else f"relate file {location}"
    return f"{kind or 'a store'} at {location}"


__all__ = ["MEMORY", "described"]

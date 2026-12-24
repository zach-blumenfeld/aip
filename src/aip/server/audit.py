"""The audit queries: what a server answers by name over its store, the record of runs and the
catalog read as one graph. Named Cypher, one body for both backends.

Served as `GET /audit` (the list) and `GET /audit/{query}` (the rows). Every query takes the same
parameters: `name`, `agent`, `session`, `user` and `draft` (optional filters on the runs; `name`
is a procedure's name or a pattern, in which `*` stands for any run of characters, so `lending_*`
is every procedure whose name starts so; `user` matches a run's `user` or its `user_id`; `draft`
true for runs of a bundle with no revision, false for runs of a published one), `window` (the last
N matching runs considered), `limit` (rows returned), `repeats` (for `repeated-cycles`) and `key`
(for `lineage`). The queries over runs are also written out, with what each answers, in
`docs/language/queries.md`, and `tests/server/test_queries.py` runs both against each backend.

They review; none of them decides who may do what, which is why the command is `aip audit` and
not `aip governance` (plan question 42).

Every query is scoped by `$names`, the list of procedure names it may answer about (null: every
one): the queries over runs share `WINDOW`'s filter on a run's name, and the queries over
revisions take `$bundles`, the bundle each of those names resolves to. `names_asked` turns
`name` into that list; on a server with an identity provider the app narrows it to the
procedures the caller may audit before a query sees it (`aip.server.app`, `scope`).

Over the windowed runs:

- `confidence-fired`: per (procedure, route, reason), how many times the route's
  `Confidence_Below` check fired, with the runs it fired in. `reason` is `below` (the answer's
  confidence was under the bound) or `absent` (the answer carried none).
- `failing-aggregations`: per (procedure, step, aggregation), how many times it was computed and
  how many of those it did not hold, with how many answers a bar turned.
- `model-answers`: per (procedure, step, question), how many answers the decision model gave,
  their mean and lowest confidence, and how long the calls took.
- `agent-work`: per (procedure, `Task_Agent` step, who answered, model, `work`), how many tasks
  and the tool calls and tokens they took, most tokens first. `work` says whose account it is:
  `reported`, the agent's own (`aip resume --work`, unchecked; `aip agent` reports its model's
  tokens), or `observed` in a record an earlier 0.9 wrote.
- `failing-scripts`: per (procedure, `Execute` step, error), the runs that stand failed at the
  step (`script_failed`, `timeout`, `requires_unmet`), with the script and the latest message. A
  run that failed there and was resumed past it no longer counts: the record keeps where a run
  stands, not the attempts before.
- `untaken-branches`: branches of a route, its `Confidence_Below` line included, that none of the
  windowed runs took, in the bundles those runs ran.
- `repeated-cycles`: per (procedure, `Loop`, exit), the runs whose loop went round more than
  `repeats` times (default 1), with the most passes and whether it ended on its `Until` or its cap.

Over the revision each published name resolves to (`name` narrows it; the other filters do not apply):

- `agent-routes`: the routes an agent's answer steers (the source class on the route's `READ_BY`
  edge is `agent`), with how many runs went through each.
- `missing-fields`: procedures whose header lacks `Use_When`, `Do_Not_Use_When` or `Avoid` lines,
  with how many of each it has.
- `empty-results`: procedures whose `End` returns nothing a step produced: every key it reads is a
  `Start` input.
- `unused-data`: keys a step produces, and questions a `Decide` asks, that no step reads, no
  aggregation or loop looks at, and the result does not return. An unread answer is a model call
  per run that changes nothing.
- `cycles`: every `For` and `Loop`, with what bounds it (the list, the count, `Until`, the cap and
  what happens there) and the keys its body produces again on every pass.
- `lineage`: for the key named by `key`, every key it is derived from, how many steps back, and
  the steps that produce each. A key is derived from what its producer read, and a collected
  list from the key each pass gathered and the list the loop went over, so the walk goes through
  a `For` (three statements and a walk here, where the others are one statement each).

These are the only queries a server answers: it keeps none of anyone's own. A question they do
not answer is asked of the file `aip export runs` writes, or of the database with its operator's
leave (`docs/server-design.md`, Audit).
"""

from __future__ import annotations

from typing import Any

from aip.server.access import covers

JSON = dict[str, Any]

DEFAULT_WINDOW = 100
DEFAULT_LIMIT = 50
DEFAULT_REPEATS = 1
SCRIPT_ERRORS = ["script_failed", "timeout", "requires_unmet"]

# The runs a query looks at: the last `$window` that match the filters.
WINDOW = """
MATCH (r:Run)
WHERE ($names IS NULL OR r.name IN $names) AND ($agent IS NULL OR r.agent = $agent)
  AND ($session IS NULL OR r.session = $session) AND ($user IS NULL OR r.user = $user OR r.user_id = $user)
  AND ($draft IS NULL OR r.draft = $draft)
WITH r ORDER BY r.updated DESC LIMIT $window
"""

CONFIDENCE_FIRED = WINDOW + """
MATCH (r)-[:HAS_ENTRY]->(e:Entry {kind: 'Route'})
WHERE e.check_fired = true
RETURN r.name AS name, e.step AS route, e.check_reason AS reason, count(e) AS fired, collect(DISTINCT r.run_id) AS run_ids
ORDER BY fired DESC, name, route, reason
LIMIT $limit
"""

FAILING_AGGREGATIONS = WINDOW + """
MATCH (r)-[:HAS_ENTRY]->(e:Entry {kind: 'Aggregate'})-[:GAVE]->(a:Answer)
WITH r.name AS name, e.step AS step, a.name AS aggregation, count(a) AS computed,
     sum(CASE WHEN a.value = false THEN 1 ELSE 0 END) AS failed, sum(a.barred) AS barred
WHERE failed > 0
RETURN name, step, aggregation, computed, failed, barred
ORDER BY failed DESC, name, step, aggregation
LIMIT $limit
"""

MODEL_ANSWERS = WINDOW + """
MATCH (r)-[:HAS_ENTRY]->(e:Entry {kind: 'Decide'})-[:GAVE]->(a:Answer)
RETURN r.name AS name, e.step AS step, a.name AS question, e.model AS model, count(a) AS answers,
       avg(a.confidence) AS mean_confidence, min(a.confidence) AS lowest_confidence, avg(e.model_seconds) AS mean_model_seconds
ORDER BY lowest_confidence, name, step, question
LIMIT $limit
"""

AGENT_WORK = WINDOW + """
MATCH (r)-[:HAS_ENTRY]->(e:Entry {kind: 'Task_Agent'})
WHERE e.work IS NOT NULL
RETURN r.name AS name, e.step AS step, e.agent AS agent, e.model AS model, e.work AS work, count(e) AS tasks,
       sum(e.tool_calls) AS tool_calls, sum(e.tokens) AS tokens
ORDER BY tokens DESC, name, step, work
LIMIT $limit
"""

FAILING_SCRIPTS = WINDOW + """
MATCH (r)-[:OF]->(:Bundle)-[:HOLDS]->(:Procedure)-[:HAS_STEP]->(s:Execute)
WHERE r.status = 'failed' AND r.error IN $script_errors AND s.name = r.error_step
RETURN r.name AS name, s.name AS step, s.script AS script, r.error AS error, count(r) AS failed,
       head(collect(r.error_message)) AS last_message, collect(r.run_id) AS run_ids
ORDER BY failed DESC, name, step, error
LIMIT $limit
"""

UNTAKEN_BRANCHES = WINDOW + """
WITH collect(r.run_id) AS runs, collect(DISTINCT r.bundle_id) AS ran
MATCH (p:Procedure)-[:HAS_STEP]->(route:Route)-[b:BRANCH|BELOW]->(t)
WHERE p.bundle_id IN ran
OPTIONAL MATCH (e:Entry {kind: 'Route'})-[:AT]->(route)
WHERE e.run_id IN runs AND ((b.below IS NOT NULL AND e.check_fired = true) OR (b.value IS NOT NULL AND e.value = b.value))
WITH p.name AS name, route.name AS route, coalesce(b.value, 'Confidence_Below ' + toString(b.below)) AS branch, t.name AS to,
     count(e) AS taken
WHERE taken = 0
RETURN name, route, branch, to
ORDER BY name, route, branch
LIMIT $limit
"""

REPEATED_CYCLES = WINDOW + """
MATCH (r)-[:HAS_ENTRY]->(e:Entry {kind: 'Loop'})
WHERE e.iterations > $repeats
RETURN r.name AS name, e.step AS loop, e.exit AS exit, count(e) AS times, max(e.iterations) AS most_passes,
       collect(DISTINCT r.run_id) AS run_ids
ORDER BY most_passes DESC, name, loop, exit
LIMIT $limit
"""

AGENT_ROUTES = """
MATCH (p:Procedure)-[:HAS_STEP]->(route:Route)<-[read:READ_BY]-(d:Data)
WHERE p.bundle_id IN $bundles AND read.source = 'agent'
OPTIONAL MATCH (e:Entry {kind: 'Route'})-[:AT]->(route)
RETURN p.name AS name, route.name AS route, d.name + coalesce('.' + read.field, '') AS reads, d.labels AS labels,
       count(DISTINCT e.run_id) AS runs
ORDER BY name, route
LIMIT $limit
"""

MISSING_FIELDS = """
MATCH (p:Procedure)
WHERE p.bundle_id IN $bundles
WITH p.name AS name, size(coalesce(p.use_when, [])) AS use_when, size(coalesce(p.do_not_use_when, [])) AS do_not_use_when,
     size(coalesce(p.avoid, [])) AS avoid
WHERE use_when = 0 OR do_not_use_when = 0 OR avoid = 0
RETURN name, use_when, do_not_use_when, avoid
ORDER BY name
LIMIT $limit
"""

EMPTY_RESULTS = """
MATCH (p:Procedure)-[:ENDS_AT]->(end:End)
WHERE p.bundle_id IN $bundles
OPTIONAL MATCH (d:Data)-[:READ_BY]->(end)
OPTIONAL MATCH (w)-[:PRODUCES]->(d)
WITH p.name AS name, collect(DISTINCT d.name) AS returns, sum(CASE WHEN w IS NULL OR w.kind = 'Start' THEN 0 ELSE 1 END) AS produced
WHERE produced = 0
RETURN name, returns
ORDER BY name
LIMIT $limit
"""

UNUSED_KEYS = """
MATCH (p:Procedure)-[:SUPPLIES]->(d:Data)<-[:PRODUCES]-(w)
WHERE p.bundle_id IN $bundles AND w.kind <> 'Start' AND w.kind <> 'Decide' AND d.runtime IS NULL
OPTIONAL MATCH (d)-[r:READ_BY]->(reader)
OPTIONAL MATCH (other)-[o:OVER|WATCHES|COLLECTS]->(d)
WITH p.name AS name, w.name AS step, w.kind AS kind, d.name AS data, d.type AS type, count(r) + count(o) AS uses
WHERE uses = 0
RETURN name, step, kind, data, type
ORDER BY name, step, data
LIMIT $limit
"""

UNUSED_ANSWERS = """
MATCH (p:Procedure)-[:HAS_STEP]->(s:Decide)-[:ASKS]->(q:Question)
WHERE p.bundle_id IN $bundles
MATCH (s)-[:PRODUCES]->(d:Data)
OPTIONAL MATCH (d)-[r:READ_BY]->(reader)
WHERE r.field IS NULL OR r.field = q.name OR r.field STARTS WITH q.name + '.'
OPTIONAL MATCH (other)-[o:OVER|WATCHES|COLLECTS]->(d)
WHERE o.field IS NULL OR o.field = q.name OR o.field STARTS WITH q.name + '.'
WITH p.name AS name, s.name AS step, s.kind AS kind, d.name + '.' + q.name AS data, q.type AS type, count(r) + count(o) AS uses
WHERE uses = 0
RETURN name, step, kind, data, type
ORDER BY name, step, data
LIMIT $limit
"""

CYCLES = """
MATCH (p:Procedure)-[:HAS_LOOP]->(l:Loop)
WHERE p.bundle_id IN $bundles
OPTIONAL MATCH (l)-[:CONTAINS]->(s:Step)-[:PRODUCES]->(d:Data)
OPTIONAL MATCH (l)-[:OVER]->(list:Data)
RETURN p.name AS name, l.name AS loop, l.kind AS kind, l.mode AS mode, list.name AS over, l.until_answer AS until, l.times AS times,
       l.at_most AS at_most, l.at_cap AS at_cap, collect(DISTINCT d.name) AS reproduces
ORDER BY name, loop
LIMIT $limit
"""

# Lineage: a key is derived from what its producer read, and a collected list from the key each
# pass gathered and the list the loop went over. Three statements give the edges; `lineage` walks them.
DERIVED_BY_STEP = """
MATCH (p:Procedure)-[:SUPPLIES]->(d:Data)<-[:PRODUCES]-(w:Step)<-[:READ_BY]-(up:Data)
WHERE p.bundle_id IN $bundles
RETURN DISTINCT p.name AS name, d.name AS key, up.name AS derived_from
"""
DERIVED_BY_LOOP = """
MATCH (p:Procedure)-[:HAS_LOOP]->(l:Loop)-[:PRODUCES]->(d:Data)
WHERE p.bundle_id IN $bundles AND l.collect_into = d.name
MATCH (l)-[:COLLECTS|OVER]->(up:Data)
RETURN DISTINCT p.name AS name, d.name AS key, up.name AS derived_from
"""
PRODUCERS = """
MATCH (p:Procedure)-[:SUPPLIES]->(d:Data)<-[:PRODUCES]-(w)
WHERE p.bundle_id IN $bundles
RETURN p.name AS name, d.name AS key, collect(DISTINCT w.name) AS produced_by
"""
LINEAGE_DEPTH = 24


def lineage(store: Any, params: JSON) -> list[JSON]:
    """Every key `$key` is derived from, in each resolved revision that has it: `{"name", "key",
    "derived_from", "steps_back", "produced_by"}`, nearest first."""
    derived: dict[tuple[str, str], set[str]] = {}
    for cypher in (DERIVED_BY_STEP, DERIVED_BY_LOOP):
        for row in store.rows(cypher, **params):
            derived.setdefault((row["name"], row["key"]), set()).add(row["derived_from"])
    producers = {(row["name"], row["key"]): sorted(row["produced_by"]) for row in store.rows(PRODUCERS, **params)}
    rows = []
    for name in sorted({name for name, key in producers if key == params["key"]}):
        seen, frontier = {params["key"]}, [params["key"]]
        for steps_back in range(1, LINEAGE_DEPTH + 1):
            frontier = sorted({up for key in frontier for up in derived.get((name, key), ()) if up not in seen})
            if not frontier:
                break
            seen.update(frontier)
            rows += [{"name": name, "key": params["key"], "derived_from": up, "steps_back": steps_back,
                      "produced_by": producers.get((name, up), [])} for up in frontier]
    return rows

# name -> (description, the statements whose rows it returns or the function that asks them, the parameters it cannot run without)
QUERIES: dict[str, tuple[str, Any, tuple[str, ...]]] = {
    "confidence-fired": ("Routes whose confidence check fired in the last N runs, by reason, with the runs it sent elsewhere.",
                         (CONFIDENCE_FIRED,), ()),
    "failing-aggregations": ("Aggregations that did not hold in the last N runs, most failures first.", (FAILING_AGGREGATIONS,), ()),
    "model-answers": ("What the decision model answered in the last N runs, per question, least confident first.", (MODEL_ANSWERS,), ()),
    "agent-work": ("What answering Task_Agent steps took in the last N runs: tasks, tool calls and tokens per step, agent and "
                   "model, as the agent reported it.", (AGENT_WORK,), ()),
    "failing-scripts": ("Execute steps that runs among the last N stand failed at, most failures first, with the latest message.",
                        (FAILING_SCRIPTS,), ()),
    "untaken-branches": ("Route branches none of the last N runs took.", (UNTAKEN_BRANCHES,), ()),
    "repeated-cycles": ("Loops that went round more than `repeats` times in the last N runs, and how each ended.", (REPEATED_CYCLES,), ()),
    "agent-routes": ("Routes an agent's answer steers, in each name's resolved revision, with the runs through them.", (AGENT_ROUTES,), ()),
    "missing-fields": ("Procedures whose header lacks Use_When, Do_Not_Use_When or Avoid lines.", (MISSING_FIELDS,), ()),
    "empty-results": ("Procedures whose result holds nothing any step produced: the End reads only Start inputs.", (EMPTY_RESULTS,), ()),
    "unused-data": ("Keys a step produces and questions a Decide asks that nothing reads and the result does not return.",
                    (UNUSED_KEYS, UNUSED_ANSWERS), ()),
    "cycles": ("Every For and Loop: what bounds it, and the keys its body produces again on every pass.", (CYCLES,), ()),
    "lineage": ("The keys the key named by `key` is derived from, how many steps back, and the steps that produce each.",
                lineage, ("key",)),
}

class InvalidQuery(ValueError):
    """A query asked without a parameter it needs (422 over HTTP)."""


def listing() -> list[JSON]:
    """The rows of `GET /audit`: the built-in queries, which are all there are."""
    return [{"query": name, "description": description, "builtin": True, "needs": list(needs)}
            for name, (description, _, needs) in QUERIES.items()]


def names_asked(store: Any, name: str | None) -> list[str] | None:
    """The procedure names `name` asks about: None for every one (nothing named), the name
    itself, or for a pattern the names of the procedures the store holds that it covers (`*`
    is any run of characters, as in a role: `aip.server.access.covers`)."""
    if name is None:
        return None
    if "*" not in name:
        return [name]
    return [held for held in store.names() if covers(name, held)]


def parameters(store: Any, name: str | None = None, agent: str | None = None, session: str | None = None, user: str | None = None,
               draft: bool | None = None, window: int = DEFAULT_WINDOW, limit: int = DEFAULT_LIMIT, repeats: int = DEFAULT_REPEATS,
               key: str | None = None, names: list[str] | None = None) -> JSON:
    """Every parameter a query is run with: the caller's, `$names` (the procedure names the
    answer is about: `names` when given, what `name` asks about otherwise), `$bundles` (the
    bundle each of those names resolves to) and `$script_errors`."""
    if names is None:
        names = names_asked(store, name)
    return dict(names=names, agent=agent, session=session, user=user, draft=draft, window=window, limit=limit, repeats=repeats,
                key=key, bundles=store.resolved_bundles(names), script_errors=SCRIPT_ERRORS)


def run(store: Any, query: str, name: str | None = None, agent: str | None = None, session: str | None = None,
        user: str | None = None, draft: bool | None = None, window: int = DEFAULT_WINDOW, limit: int = DEFAULT_LIMIT,
        repeats: int = DEFAULT_REPEATS, key: str | None = None, names: list[str] | None = None) -> list[JSON]:
    """Rows of one named query over `store` (an `aip.server.store.Store`). `name` is a
    procedure's name or a pattern; `names`, when given, is the list of names to answer about
    in its place (what a caller may audit of it). `KeyError` for a name that is not a query;
    `InvalidQuery` when a parameter the query needs is missing."""
    params = parameters(store, name=name, agent=agent, session=session, user=user, draft=draft, window=window, limit=limit,
                        repeats=repeats, key=key, names=names)
    if query not in QUERIES:
        raise KeyError(query)
    _, statements, needs = QUERIES[query]
    missing = [p for p in needs if params.get(p) is None]
    if missing:
        raise InvalidQuery(f"the audit query {query} needs {', '.join(missing)}")
    if callable(statements):
        return statements(store, params)[:limit]
    rows = [row for cypher in statements for row in store.rows(cypher, **params)]
    return rows[:limit]


__all__ = ["DEFAULT_LIMIT", "DEFAULT_REPEATS", "DEFAULT_WINDOW", "QUERIES", "InvalidQuery", "listing", "names_asked", "parameters",
           "run"]

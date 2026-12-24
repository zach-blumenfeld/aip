"""What the store keeps of a run, and every query the docs print over it, on each backend.

`docs/language/queries.md` is run whole: each `cypher` block must execute against a store
holding the examples and a run of each kind (`scenes.record`), and the blocks of its second
half, the server's store, must answer what their headings say. The named audit queries
(`aip.server.audit`) are checked the same way, so the document, the server and the two
databases cannot drift apart unnoticed; so are the queries someone stores, and the file
`aip export runs` writes, which must answer the document's queries as the store does.

Last, whom the audit queries and the export answer about (aip#55): `name` is a name or a pattern
on every server, and on a server with an identity provider the answer covers what was asked and
the caller may audit, over a store with the runs of two teams (`scenes.teams`)."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

import aip
from aip.compiler import example_dir, relate
from aip.server import audit
from scenes import CALM, POLICIES, client, record, teams
from served import serve

DOC = Path(__file__).parent.parent.parent / "docs" / "language" / "queries.md"


def blocks() -> dict[str, list[str]]:
    """The document's Cypher, by the heading each block stands under."""
    out: dict[str, list[str]] = {}
    heading = ""
    for part in re.split(r"(?m)^(#{2,3} .+)$", DOC.read_text()):
        if part.startswith("#"):
            heading = part.lstrip("# ").strip()
        else:
            found = re.findall(r"```cypher\n(.*?)```", part, re.DOTALL)
            if found:
                out[heading] = found
    return out


@pytest.fixture
def scene(served, tmp_path):
    ids = record(served, tmp_path)
    return served.store, ids


def test_every_query_in_the_document_runs(scene):
    store, ids = scene
    doc = blocks()
    assert len(doc) == 18 and sum(len(q) for q in doc.values()) == 21, sorted(doc)
    for heading, queries in doc.items():
        for cypher in queries:
            store.rows(cypher, run_id=ids["policy"], key="check_summary")     # raises if the database refuses it


def test_the_bundle_queries_see_every_bundle_in_the_store(scene):
    store, _ = scene
    doc = blocks()
    routes = store.rows(doc["Routes, and what steers them"][0])
    assert {(r["procedure"], r["route"], r["reads"], r["source"]) for r in routes} == {
        ("billing_support", "by_tone", "triage_decision.tone", "measured"), ("billing_support_agent", "by_tone", "tone", "agent")}
    questions = store.rows(doc["Decisions and their questions"][0])
    assert [q["question"] for q in questions if q["procedure"] == "fixed_policy"] == ["pii", "claims", "tone", "length"]


def test_revisions_and_drafts(scene):
    store, _ = scene
    doc = blocks()
    revisions = store.rows(doc["Revisions"][0])
    assert [(r["name"], r["revision"], r["retired"], r["pinned"]) for r in revisions] == [
        ("billing_support", "1", False, None), ("billing_support_agent", "1", False, None), ("dynamic_policy", "1", False, None)]
    store.pin("billing_support", "1")
    assert store.rows(doc["Revisions"][0])[0]["pinned"] == "1"
    [draft] = store.rows(doc["Drafts"][0])
    assert (draft["name"], draft["runs"]) == ("fixed_policy", 2)


def test_a_runs_path_and_its_time(scene):
    store, ids = scene
    doc = blocks()
    path = store.rows(doc["A run's path"][0], run_id=ids["policy"])
    assert [(r["seq"], r["step"], r["kind"]) for r in path] == [
        (0, "start", "Start"), (1, "draft", "Task_Agent"), (2, "check", "Decide"), (3, "summarize_check", "Aggregate"),
        (4, "fix", "Task_Agent"), (5, "check", "Decide"), (6, "summarize_check", "Aggregate"), (7, "revise", "Loop"), (8, "end", "End")]
    assert [r["passes"] for r in path][2:7] == [["revise 0"]] * 3 + [["revise 1"]] * 2 and path[0]["passes"] is None
    assert all(isinstance(r["seconds"], float) for r in path if r["kind"] != "Loop") and path[7]["seconds"] is None
    fired = store.rows(doc["A run's path"][0], run_id=ids["fired"])
    assert [(r["step"], r["went_to"]) for r in fired] == [("start", None), ("triage", None), ("by_tone", "escalate"), ("escalate", None), ("end", None)]
    drawn = store.rows(doc["A run's path"][1], run_id=ids["policy"])
    assert len(drawn) == 9 and sum(1 for r in drawn if r["next"] is None) == 1, "one chain, start to end"

    time = {r["step"]: r for r in store.rows(doc["Where a run's time went"][0], run_id=ids["policy"])}
    assert (time["check"]["ran"], time["fix"]["ran"], time["draft"]["kind"]) == (2, 1, "Task_Agent")
    assert time["check"]["model_seconds"] is not None and time["check"]["model_seconds"] <= time["check"]["seconds"] + 1e-6
    assert time["draft"]["waited_seconds"] is not None and time["fix"]["waited_seconds"] is not None, "the wait for the agent is kept apart"
    assert not time["check"]["waited_seconds"]


def test_checks_answers_and_aggregations(scene):
    store, ids = scene
    doc = blocks()
    [fired] = store.rows(doc["Routes whose check fired, and why"][0])
    assert fired == {"procedure": "billing_support", "route": "by_tone", "reason": "below", "answer": "triage_decision.tone",
                     "confidence": 0.6, "bound": 0.9, "went_to": "escalate", "run": ids["fired"]}

    answers = store.rows(doc["What the model answered, and how sure it was"][0])
    assert len(answers) == 2 * 2 + 2 * 4 + 3 * 4 + 2 * 3, "two billing runs, the policy run's two checks, the capped run's three, the batch's two"
    assert answers[0]["confidence"] <= answers[-1]["confidence"]
    tone = next(a for a in answers if a["run"] == ids["fired"] and a["question"] == "tone")
    assert (tone["value"], tone["confidence"], tone["type"], tone["model"], tone["passes_in_call"]) == ("calm", 0.6, "choice", "jev-1", 1)
    batched = [a for a in answers if a["run"] == ids["batched"]]
    assert {a["passes_in_call"] for a in batched} == {len(POLICIES)} and {a["question"] for a in batched} == {"follows"}
    assert sorted(a["value"] for a in batched) == [False] + [True] * 5

    failing = store.rows(doc["Aggregations that fail most often"][0])
    assert [(r["procedure"], r["step"], r["aggregation"], r["mode"], r["computed"], r["failed"]) for r in failing] == [
        ("fixed_policy", "summarize_check", "all_hold", "All", 5, 4), ("dynamic_policy", "summarize_check", "all_hold", "All", 2, 1)]
    assert failing[0]["barred"] == 4 + 3 * 4, "0.6 and 0.3 are answers the 0.7 bar turned; 0.9 is not"


def test_lineage_tasks_and_loops(scene):
    store, ids = scene
    doc = blocks()
    lineage = store.rows(doc["The lineage of a key"][0], run_id=ids["policy"], key="check_summary")
    assert lineage, "a path from the steps upstream to the key"
    produced = store.rows(doc["The lineage of a key"][1], run_id=ids["policy"], key="check_summary")
    assert [(r["seq"], r["produced_by"], r["passes"], r["read"]) for r in produced] == [
        (3, "summarize_check", ["revise 0"], ["policy_check"]), (6, "summarize_check", ["revise 1"], ["policy_check"])]
    work = store.rows(doc["The lineage of a key"][1], run_id=ids["policy"], key="work")
    assert [(r["seq"], r["produced_by"]) for r in work] == [(1, "draft"), (4, "fix")]

    tasks = store.rows(doc["Who answered the tasks"][0])
    who = {(r["procedure"], r["task"], r["agent"], r["session"]): r["answered"] for r in tasks}
    assert who[("billing_support", "reply", "claude", "s1")] == 1 and who[("billing_support_agent", "triage", "codex", "s2")] == 1
    assert who[("fixed_policy", "fix", "codex", "s2")] == 1 and who[("fixed_policy", "fix", "codex", None)] == 3
    assert all(r["mean_wait_seconds"] is not None for r in tasks)

    loops = {(r["procedure"], r["loop"], r["reason"]): r for r in store.rows(doc["Why loops ended"][0])}
    assert loops[("fixed_policy", "revise", "until")]["exit_at"] == "summarize_check" and loops[("fixed_policy", "revise", "until")]["mean_passes"] == 2
    assert (loops[("fixed_policy", "revise", "cap")]["exit_at"], loops[("fixed_policy", "revise", "cap")]["mean_passes"]) == ("head", 3)
    assert (loops[("dynamic_policy", "review", "items")]["times"], loops[("dynamic_policy", "review", "items")]["mean_passes"]) == (2, 3)

    until = store.rows(doc["Passes that ran because `Until` did not hold yet"][0], run_id=ids["capped"])
    assert [(r["first_step"], r["passes"], r["tested_at"]) for r in until] == [("check", [f"revise {n}"], "head") for n in range(3)]


def test_what_the_store_keeps_of_a_run(scene):
    """The fields R5 added to the record are on the nodes (plan S1), so a query can ask where
    time goes and who answered."""
    store, ids = scene
    [run] = store.rows("MATCH (r:Run {run_id: $id})-[:OF]->(b:Bundle) RETURN properties(r) AS run, b.draft AS draft", id=ids["capped"])
    assert run["draft"] is True
    kept = run["run"]
    assert (kept["status"], kept["error"], kept["error_step"], kept["agent"], kept["user"], kept["draft"]) == (
        "failed", "loop_cap", "revise", "codex", "zach", True)
    assert kept["started"] and kept["finished"] and kept["entries"] == 12 and kept["bundle_id"]
    [paused] = store.rows("MATCH (r:Run {run_id: $id}) RETURN r.started AS started, r.finished AS finished, r.status AS status", id=ids["calm"])
    assert paused["status"] == "done" and paused["started"] < paused["finished"]

    entries = store.rows("MATCH (e:Entry {run_id: $id}) RETURN properties(e) AS e ORDER BY e.seq", id=ids["batched"])
    check = next(e["e"] for e in entries if e["e"]["step"] == "check")
    assert (check["batched"], check["batch_size"], check["model"], check["loop"], check["loops"]) == (
        True, 3, "jev-1", "review", ["revise 0", "review 0"])
    assert check["model_seconds"] >= 0 and check["seconds"] >= 0 and check["bundle_id"] == entries[0]["e"]["bundle_id"]
    fix = next(e["e"] for e in entries if e["e"]["step"] == "fix")
    assert (fix["agent"], fix.get("session")) == ("tests", None) and fix["waited_seconds"] >= 0, "a null is no property"
    exits = [(e["e"]["step"], e["e"]["exit"], e["e"].get("exit_where"), e["e"]["iterations"]) for e in entries if "exit" in e["e"]]
    assert exits == [("review", "items", None, 3), ("review", "items", None, 3), ("revise", "until", "summarize_check", 2)]
    [cap] = store.rows("MATCH (e:Entry {run_id: $id, kind: 'Loop'}) RETURN e.exit AS exit, e.exit_where AS exit_at", id=ids["capped"])
    assert cap == {"exit": "cap", "exit_at": "head"}

    at = store.rows("MATCH (e:Entry {run_id: $id})-[:AT]->(n) RETURN count(e) AS linked, count(DISTINCT n.bundle_id) AS bundles", id=ids["batched"])
    assert at == [{"linked": len(entries), "bundles": 1}], "every entry stands on its step or loop, in the bundle it ran"
    agent = store.rows("MATCH (:Entry {run_id: $id})-[:GAVE]->(a:Answer) RETURN a.name AS name, a.value AS value, a.source AS source, "
                       "a.confidence AS confidence ORDER BY name", id=ids["agent"])
    assert agent == [{"name": "billing", "value": True, "source": "agent", "confidence": None},
                     {"name": "tone", "value": "angry", "source": "agent", "confidence": None}], "an agent's answer has no confidence"


def test_the_named_audit_queries(scene, served):
    store, ids = scene
    assert [q["query"] for q in audit.listing()] == list(audit.QUERIES)
    fired = audit.run(store, "confidence-fired")
    assert fired == [{"name": "billing_support", "route": "by_tone", "reason": "below", "fired": 1, "run_ids": [ids["fired"]]}]
    assert audit.run(store, "confidence-fired", agent="codex") == [] and audit.run(store, "confidence-fired", session="s1") == fired
    assert audit.run(store, "confidence-fired", window=1) == [], "only the newest run is looked at"
    assert audit.run(store, "confidence-fired", draft=False) == fired and audit.run(store, "confidence-fired", draft=True) == []

    failing = audit.run(store, "failing-aggregations")
    assert [(r["name"], r["step"], r["aggregation"], r["computed"], r["failed"]) for r in failing] == [
        ("fixed_policy", "summarize_check", "all_hold", 5, 4), ("dynamic_policy", "summarize_check", "all_hold", 2, 1)]
    assert [r["name"] for r in audit.run(store, "failing-aggregations", user="ci")] == ["dynamic_policy"]
    assert [r["name"] for r in audit.run(store, "failing-aggregations", draft=True)] == ["fixed_policy"], "the folder's runs are a draft's"
    assert [r["name"] for r in audit.run(store, "failing-aggregations", draft=False)] == ["dynamic_policy"]

    asked = audit.run(store, "model-answers", name="billing_support")
    assert [(r["question"], r["answers"], r["lowest_confidence"]) for r in asked] == [("tone", 2, 0.6), ("billing", 2, 0.94)]
    assert asked[0]["mean_confidence"] == pytest.approx((0.6 + 0.95) / 2)

    assert audit.run(store, "agent-routes") == [
        {"name": "billing_support_agent", "route": "by_tone", "reads": "tone", "labels": ["angry", "calm"], "runs": 1}]

    from aip.client.server import Server, ServerError

    api = Server("http://testserver", token="reader", session=served)
    assert [q["path"] for q in api.audit()] == [f"/audit/{q}" for q in audit.QUERIES]
    assert api.audit("confidence-fired", name="billing_support", limit=5) == fired
    with pytest.raises(ServerError) as unknown:
        api.audit("manual-decisions")
    assert (unknown.value.status, unknown.value.kind) == (404, "not_found"), "retired with the fallback: no answer is given by hand"
    with pytest.raises(ServerError) as old:
        api.get("/governance")
    assert old.value.status == 404, "the endpoint is /audit"


def test_the_audit_of_what_runs_did(scene, served, tmp_path):
    """The queries over the windowed runs that 0.8 had and the new record answers again."""
    store, ids = scene
    untaken = audit.run(store, "untaken-branches")
    assert [(r["name"], r["route"], r["branch"], r["to"]) for r in untaken] == [
        ("billing_support", "by_tone", "angry", "escalate"), ("billing_support_agent", "by_tone", "calm", "reply")], \
        "the model never said angry (the check sent the unsure run to escalate, which is the Confidence_Below line taken)"
    assert audit.run(store, "untaken-branches", name="billing_support", session="none-such") == [], "a bundle no windowed run ran is not judged"

    repeated = audit.run(store, "repeated-cycles")
    assert [(r["name"], r["loop"], r["exit"], r["most_passes"], r["run_ids"]) for r in repeated] == [
        ("fixed_policy", "revise", "cap", 3, [ids["capped"]]), ("dynamic_policy", "revise", "until", 2, [ids["batched"]]),
        ("fixed_policy", "revise", "until", 2, [ids["policy"]])]
    assert [r["exit"] for r in audit.run(store, "repeated-cycles", repeats=2)] == ["cap"]
    assert {r["loop"] for r in repeated} == {"revise"}, "a For's passes are its list's length, not a repeat"

    assert audit.run(store, "failing-scripts") == []
    folder = tmp_path / "billing-support-agent"
    shutil.copytree(example_dir("billing-support-agent"), folder)
    (folder / "scripts" / "escalate.py").write_text("import sys\nprint('ticket service unreachable', file=sys.stderr)\nsys.exit(3)\n")
    c = client(served, agent="codex")
    paused = c.run(folder, {"message": CALM}, workdir=tmp_path)
    with pytest.raises(aip.RunError) as failed:
        c.resume(paused, {"billing": True, "tone": "angry"})
    [row] = audit.run(store, "failing-scripts")
    assert (row["name"], row["step"], row["script"], row["error"], row["failed"], row["run_ids"]) == (
        "billing_support_agent", "escalate", "scripts/escalate.py", "script_failed", 1, [failed.value.run_id])
    assert "exit" in row["last_message"] or "3" in row["last_message"]
    assert audit.run(store, "failing-scripts", draft=False) == [] and len(audit.run(store, "failing-scripts", draft=True)) == 1


def test_the_audit_of_what_is_published(scene):
    """The queries over the revision each name resolves to: no run is needed to ask them."""
    store, _ = scene
    assert audit.run(store, "missing-fields") == [{"name": "dynamic_policy", "use_when": 1, "do_not_use_when": 0, "avoid": 1}]
    assert audit.run(store, "missing-fields", name="billing_support") == []
    assert audit.run(store, "empty-results") == [], "every example returns something a step made"
    unused = audit.run(store, "unused-data")
    assert [(r["name"], r["step"], r["kind"], r["data"]) for r in unused] == [
        ("billing_support_agent", "triage", "Task_Agent", "billing"), ("billing_support", "triage", "Decide", "triage_decision.billing")], \
        "billing is asked and nothing reads it; an answer a For collects is used"
    loops = {r["loop"]: r for r in audit.run(store, "cycles")}
    assert set(loops) == {"review", "revise"}
    assert (loops["review"]["kind"], loops["review"]["over"], loops["review"]["reproduces"]) == ("For", "policies", ["verdict"])
    assert (loops["revise"]["mode"], loops["revise"]["until"], loops["revise"]["at_most"], loops["revise"]["at_cap"]) == (
        "Until", "check_summary.all_hold", 3, "Else_Fail")
    assert sorted(loops["revise"]["reproduces"]) == ["check_summary", "work"]

    with pytest.raises(audit.InvalidQuery):
        audit.run(store, "lineage")
    lineage = audit.run(store, "lineage", key="check_summary")
    assert [(r["derived_from"], r["steps_back"], r["produced_by"]) for r in lineage] == [
        ("verdicts", 1, ["review"]), ("policies", 2, ["start"]), ("verdict", 2, ["check"]), ("policy", 3, []),
        ("work", 3, ["draft", "fix"]), ("task", 4, ["start"])], "through the For: the list from each pass's verdict"
    assert {r["name"] for r in lineage} == {"dynamic_policy"} and audit.run(store, "lineage", key="no_such_key") == []


def test_the_server_keeps_no_query_of_ones_own(scene, served):
    """Stored audit queries are gone (aip#55): `PUT` and `DELETE /audit/{name}` are not routes, a
    name that is not a built-in is not a query, and an `AuditQuery` node an earlier server left
    in the store is neither listed nor run."""
    from aip.client.server import Server, ServerError

    store, ids = scene
    api = Server("http://testserver", token="secret", session=served)
    body = {"cypher": "MATCH (r:Run) RETURN r.agent AS agent", "description": "Who runs."}
    assert served.request("PUT", "/audit/x", json=body, headers={"Authorization": "Bearer secret"}).status_code == 405
    assert served.request("DELETE", "/audit/x", headers={"Authorization": "Bearer secret"}).status_code == 405
    for route in served.app.routes:
        if getattr(route, "path", "").startswith("/audit"):
            assert route.methods <= {"GET", "HEAD"}, route.path

    store.graph.write(lambda tx: tx.run("CREATE (:AuditQuery {name: 'left-behind', description: 'From 0.9.', "
                                        "cypher: 'MATCH (r:Run) RETURN r.agent AS agent'})"))
    listed = api.audit()
    assert [q["query"] for q in listed] == list(audit.QUERIES) and all(q["builtin"] for q in listed)
    with pytest.raises(ServerError) as unknown:
        api.audit("left-behind")
    assert (unknown.value.status, unknown.value.kind) == (404, "not_found")
    assert len(store.rows("MATCH (q:AuditQuery) RETURN q.name AS name")) == 1, "the node is left alone"
    store.graph.write(lambda tx: tx.run("MATCH (q:AuditQuery) DELETE q"))                   # the scene is shared


def test_an_export_is_a_store_of_its_own(scene, served, tmp_path):
    """`aip export runs`: the runs that match and the procedures they ran, as one Relate file
    the document's queries answer on."""
    from aip.client.server import Server, ServerError

    store, ids = scene
    c = aip.Client(Server("http://testserver", token="reader", session=served))
    everything = c.export_runs(tmp_path / "audit.rl")
    assert (everything.runs, everything.bundles, everything.path) == (6, 4, tmp_path / "audit.rl")
    doc = blocks()
    with relate.open(everything.path) as conn:
        def ask(cypher, **params):
            return [dict(r) for r in conn.execute(cypher, params)]

        assert ask("MATCH (r:Run) RETURN count(r) AS runs") == [{"runs": 6}]
        for heading, queries in doc.items():
            for cypher in queries:
                ask(cypher, run_id=ids["policy"], key="check_summary")
        path = ask(doc["A run's path"][0], run_id=ids["policy"])
        assert path == store.rows(doc["A run's path"][0], run_id=ids["policy"]), "the same record, entry for entry"
        assert ask(doc["Routes whose check fired, and why"][0]) == store.rows(doc["Routes whose check fired, and why"][0])
        assert ask(doc["Revisions"][0]) == store.rows(doc["Revisions"][0])
        assert [(d["name"], d["runs"]) for d in ask(doc["Drafts"][0])] == [("fixed_policy", 2)]
        [kept] = ask("MATCH (r:Run {run_id: $id}) RETURN r.user AS user, r.agent AS agent, r.draft AS draft, r.json AS json", id=ids["batched"])
        assert (kept["user"], kept["agent"], kept["draft"]) == ("ci", "tests", False)
    assert store.run(ids["batched"])["identity"]["user"] == "ci"

    one = c.export_runs(tmp_path / "policy.rl", "fixed_policy")
    assert (one.runs, one.bundles) == (2, 1)
    with relate.open(one.path) as conn:
        assert [dict(r) for r in conn.execute("MATCH (p:Procedure) RETURN p.name AS name")] == [{"name": "fixed_policy"}]
        assert [dict(r) for r in conn.execute("MATCH (n:Name) RETURN count(n) AS names")] == [{"names": 0}], "a draft has no revision"
    assert c.export_runs(tmp_path / "codex.rl", agent="codex", since="2026-01-01").runs == 3
    assert c.export_runs(tmp_path / "published.rl", draft=False, session="s1").runs == 2
    with pytest.raises(ServerError) as none:
        c.export_runs(tmp_path / "none.rl", since="2999-01-01")
    assert (none.value.status, none.value.kind) == (404, "not_found") and not (tmp_path / "none.rl").exists()
    with pytest.raises(ServerError) as bad:
        c.export_runs(tmp_path / "bad.rl", since="last tuesday")
    assert (bad.value.status, bad.value.kind) == (422, "invalid_request")
    with pytest.raises(aip.AipError) as exists:
        c.export_runs(tmp_path / "audit.rl")
    assert "exists" in str(exists.value)
    assert c.export_runs(tmp_path / "audit.rl", "billing_support", force=True).runs == 2


# ------------------------------------------------- scoped by name (aip#55)

COVERED = "X-AIP-Covered"
NEEDS = {"lineage": {"key": "check_summary"}}                     # the parameters a query cannot run without


@pytest.fixture
def two_teams(backend, tmp_path):
    """A server with an identity provider over the runs of two teams, and each team's procedure names."""
    served = serve("provider", backend=backend)
    names = teams(served, tmp_path, token=served.token)
    assert sorted(served.store.names()) == sorted(names["lending"] + names["hr"])
    return served, names


def refused(reply, *said: str) -> dict:
    assert reply.status_code == 403, (reply.status_code, reply.text)
    error = reply.json()["error"]
    assert error["kind"] == "forbidden" and all(words in error["message"] for words in said), error
    return error


def test_each_query_answers_an_auditor_about_what_they_may_audit(two_teams):
    """Each of the thirteen queries, asked by an auditor of `lending_*`: lending rows only; asked
    about `hr_*`, refused; asked about `*`, answered, naming what it covered."""
    served, names = two_teams
    lending, hr = names["lending"], names["hr"]
    ada = served.provider.headers("ada", ["aip:audit:lending_*"])           # an auditor of the lending procedures
    eve = served.provider.headers("eve", ["aip:audit:*"])                    # an auditor of everything

    def ask(who, query: str, **params):
        return served.request("GET", f"/audit/{query}", params={**NEEDS.get(query, {}), **params}, headers=who)

    def rows(who, query: str, covered: list[str] | None = None, **params) -> list[dict]:
        reply = ask(who, query, **params)
        assert reply.status_code == 200, (query, params, reply.text)
        said = reply.headers.get(COVERED)
        assert (None if said is None else said.split(", ")) == covered, (query, params, said)
        return reply.json()

    assert len(audit.QUERIES) == 13
    for query in audit.QUERIES:
        everything = rows(eve, query)
        teams_seen = {row["name"].split("_")[0] for row in everything}
        assert teams_seen == {"lending", "hr"}, f"{query}: the store has rows about both teams"
        of_lending = [row for row in everything if row["name"] in lending]
        assert rows(eve, query, name="*") == everything and rows(eve, query, name="hr_*") == [r for r in everything if r["name"] in hr], \
            "who may audit everything is answered about all that was asked, and nothing says otherwise"

        assert rows(ada, query, name="lending_*") == of_lending, f"{query}: lending rows only"
        assert rows(ada, query, covered=lending) == of_lending, f"{query}: nothing named is everything the caller may audit"
        assert rows(ada, query, covered=lending, name="*") == of_lending, f"{query}: wider than permitted, the part that is, named"
        assert rows(ada, query, covered=lending[:2], name="*_billing_*") == [r for r in of_lending if "_billing_" in r["name"]]
        one = rows(ada, query, name=lending[0])
        assert one == [row for row in of_lending if row["name"] == lending[0]]

        error = refused(ask(ada, query, name="hr_*"), "ada may not read other users' runs of any procedure matching 'hr_*'", "`aip:audit:hr_*`")
        assert error["needs"] == ["aip:audit:hr_*"] and error["procedure"] == "hr_*"
        error = refused(ask(ada, query, name=hr[0]), f"ada may not read other users' runs of the procedure {hr[0]!r}", f"`aip:audit:{hr[0]}`")
        assert error["needs"] == [f"aip:audit:{hr[0]}"] and error["procedure"] == hr[0]
        refused(ask(ada, query, name="payroll_*"), "matching 'payroll_*'")       # outside the roles, refused though it covers nothing
        assert rows(eve, query, name="payroll_*") == [] and rows(ada, query, name="lending_none_*") == [], \
            "inside the roles, a pattern that covers nothing is an empty answer"


def test_a_scope_follows_the_roles_and_nothing_else(two_teams):
    """Roles add up; a run role, the publish role and no role audit nothing; filters narrow inside the scope."""
    served, names = two_teams
    lending, hr = names["lending"], names["hr"]

    def answer(roles: list[str], **params):
        return served.request("GET", "/audit/model-answers", params=params, headers=served.provider.headers("zoe", roles))

    both = answer(["aip:audit:lending_billing_support", f"aip:audit:{hr[0]}"], name="*")
    assert both.headers[COVERED] == f"{hr[0]}, lending_billing_support" and {r["name"] for r in both.json()} == {hr[0], "lending_billing_support"}
    assert COVERED not in answer(["aip:audit:lending_*", "aip:audit:hr_*"]).headers, "between them the roles cover every procedure"
    quiet = answer(["aip:audit:lending_*"], agent="nobody-at-all")
    assert quiet.json() == [] and quiet.headers[COVERED] == ", ".join(lending), "a filter that matches nothing is an empty answer"
    none_held = answer(["aip:audit:payroll_*"])
    assert none_held.status_code == 200 and none_held.json() == [] and none_held.headers[COVERED] == "", "an audit role over no procedure here"
    for roles in (["aip:run:*"], ["aip:publish"], []):
        refused(answer(roles), "zoe may not ask the audit queries or export runs", "`aip:audit:` role")
        refused(answer(roles, name="*"), "matching '*'", "`aip:audit:*`")
        refused(answer(roles, name=lending[0]), f"the procedure {lending[0]!r}")
    refused(served.request("GET", "/audit/no-such-query", headers=served.provider.headers("zoe", [])))
    unknown = served.request("GET", "/audit/no-such-query", params={"name": "hr_*"}, headers=served.provider.headers("zoe", ["aip:audit:lending_*"]))
    assert unknown.status_code == 404
    listed = served.request("GET", "/audit", headers=served.provider.headers("zoe", ["aip:audit:payroll_*"]))
    assert [q["query"] for q in listed.json()] == list(audit.QUERIES), "the list of queries is for anyone with an audit role"
    preflight = served.request("GET", "/audit/cycles", params={"name": "*"},
                               headers={**served.provider.headers("zoe", ["aip:audit:lending_*"]), "Origin": "http://localhost:5173"})
    assert preflight.headers["access-control-expose-headers"] == COVERED, "a page may read the header (the console)"


def test_an_export_holds_only_the_runs_the_caller_may_audit(two_teams, tmp_path, monkeypatch, capsys):
    """`GET /export/runs` under the same scope, and what the SDK and the command make of it."""
    from aip.client.server import Server, ServerError

    served, names = two_teams
    lending, hr = names["lending"], names["hr"]
    ran = [name for name in lending if not name.endswith("_echo")]            # the echo is never run

    def client(user: str, *roles: str) -> aip.Client:
        return aip.Client(Server("http://testserver", token=served.provider.sign(user, list(roles)), session=served))

    def held(path) -> tuple[list[str], list[str]]:
        with relate.open(path, read_only=True) as conn:
            runs = [dict(r)["name"] for r in conn.execute("MATCH (r:Run) RETURN r.name AS name ORDER BY name")]
            procedures = [dict(r)["name"] for r in conn.execute("MATCH (p:Procedure) RETURN DISTINCT p.name AS name ORDER BY name")]
        return runs, procedures

    eve, ada = client("eve", "aip:audit:*"), client("ada", "aip:audit:lending_*")
    everything = eve.export_runs(tmp_path / "everything.rl")
    assert (everything.runs, everything.procedures, everything.covered) == (10, 8, None)
    for file, name, covered in (("mine.rl", None, lending), ("star.rl", "*", lending), ("lending.rl", "lending_*", None)):
        exported = ada.export_runs(tmp_path / file, name)
        assert (exported.runs, exported.procedures, exported.bundles, exported.covered) == (5, 4, 5, covered), file
        runs, procedures = held(exported.path)
        assert len(runs) == 5 and set(runs) == set(ran) and procedures == ran, "only the lending runs, and the procedures they ran"
    one = ada.export_runs(tmp_path / "one.rl", "lending_fixed_policy")
    assert (one.runs, one.covered) == (1, None) and held(one.path) == (["lending_fixed_policy"], ["lending_fixed_policy"])
    for name, said in (("hr_*", "matching 'hr_*'"), (hr[0], f"the procedure {hr[0]!r}"), ("payroll_*", "matching 'payroll_*'")):
        with pytest.raises(ServerError) as refusal:
            ada.export_runs(tmp_path / "refused.rl", name)
        assert (refusal.value.status, refusal.value.kind) == (403, "forbidden") and said in refusal.value.message
        assert not (tmp_path / "refused.rl").exists()
    with pytest.raises(ServerError) as nothing:
        ada.export_runs(tmp_path / "none.rl", "lending_echo")
    assert (nothing.value.status, nothing.value.kind) == (404, "not_found"), "inside the roles, no run is no run"
    with pytest.raises(ServerError) as runner:
        client("ravi", "aip:run:*").export_runs(tmp_path / "runner.rl")
    assert runner.value.status == 403 and "may not ask the audit queries or export runs" in runner.value.message

    rows = ada.audit("confidence-fired", name="*")
    assert [r["name"] for r in rows] == ["lending_billing_support"] and rows.covered == lending
    assert ada.audit("confidence-fired", name="lending_*").covered is None and eve.audit("confidence-fired").covered is None
    with pytest.raises(ServerError) as refusal:
        ada.audit("confidence-fired", name="hr_*")
    assert refusal.value.extra == {"needs": ["aip:audit:hr_*"], "procedure": "hr_*"}

    from aip.client import cli

    monkeypatch.setattr(cli, "_server", lambda: ada.server)
    covered = f"aip: covered {', '.join(lending)}: the procedures asked about that you may audit\n"
    assert cli.main(["audit", "confidence-fired", "--name", "*"]) == 0
    said = capsys.readouterr()
    assert [r["name"] for r in json.loads(said.out)] == ["lending_billing_support"] and said.err == covered
    assert cli.main(["audit", "confidence-fired", "--name", "lending_*"]) == 0 and capsys.readouterr().err == ""
    assert cli.main(["audit", "confidence-fired", "--name", "lending_none_*"]) == 0
    assert capsys.readouterr() == ("[]\n", ""), "a pattern is not a mistyped name"
    assert cli.main(["audit", "confidence-fired", "--name", "hr_*"]) == 1
    assert capsys.readouterr().err == ("aip: forbidden: ada may not read other users' runs of any procedure matching 'hr_*': that needs an "
                                       "`aip:audit:` role that covers one, such as `aip:audit:hr_*`\n")
    assert cli.main(["export", "runs", "-o", str(tmp_path / "cli.rl")]) == 0
    said = capsys.readouterr()
    assert said.out == f"wrote 5 run(s) of 4 procedure(s) (5 bundles: each revision and each draft is one) to {tmp_path / 'cli.rl'}\n" and said.err == covered


def test_a_name_is_a_pattern_on_every_server(scene, served, tmp_path):
    """An open server and one with tokens take a pattern too, and say nothing of what it covered:
    there every caller is answered about everything."""
    from aip.client.server import Server

    store, ids = scene
    api = Server("http://testserver", token="reader", session=served)
    for query in audit.QUERIES:
        everything = api.audit(query, **NEEDS.get(query, {}))
        assert everything.covered is None
        billing = api.audit(query, name="billing_*", **NEEDS.get(query, {}))
        assert billing == [row for row in everything if row["name"].startswith("billing_")] and billing.covered is None, query
        assert api.audit(query, name="*", **NEEDS.get(query, {})) == everything
        assert api.audit(query, name="*_policy", **NEEDS.get(query, {})) == [row for row in everything if row["name"].endswith("_policy")]
        assert api.audit(query, name="no_such_*", **NEEDS.get(query, {})) == []
    assert [r["name"] for r in api.audit("model-answers", name="billing_*")] == ["billing_support"] * 2
    assert audit.run(store, "missing-fields", name="*_policy") == audit.run(store, "missing-fields")
    assert audit.names_asked(store, None) is None and audit.names_asked(store, "x") == ["x"]
    assert audit.names_asked(store, "billing_*") == ["billing_support", "billing_support_agent"]

    c = aip.Client(api)
    exported = c.export_runs(tmp_path / "billing.rl", "billing_*")
    assert (exported.runs, exported.procedures, exported.covered) == (3, 2, None)
    assert (c.export_runs(tmp_path / "policies.rl", "*_policy").runs, c.export_runs(tmp_path / "all.rl", "*").runs) == (3, 6)
    open_server = serve("open", backend=served.backend)
    for path in ("/audit/cycles", "/export/runs"):
        reply = open_server.request("GET", path, params={"name": "*_policy"})
        assert reply.status_code == 200 and COVERED not in reply.headers, path

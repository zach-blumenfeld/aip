"""`aip resume RUN --to TARGET` (`Client.resume(..., to=...)`): a stopped run continues on a
corrected bundle of the same procedure, and the move is kept in the run's record.

A run is pinned to the bundle it started with, which is what makes its record trustworthy. When
the fix for a failed step is in the procedure's own folder (a script, a prompt), the fixed folder
is a new bundle, and a retry of the old one fails the same way. `--to` moves the run onto the new
bundle: only a failed or paused run, only a bundle of the same procedure, and only when every node
the run stands at (its position, its loops, the passes of a `For`) is in the new bundle. The move
is written to the run's `moves`, with the bundle each history entry before it ran on, and on a
server the entries already recorded stay linked to the steps of the bundle they ran on."""

from __future__ import annotations

import io
import json
import shutil
from contextlib import redirect_stderr, redirect_stdout

import pytest
from aip.compiler import example_dir, relate

import aip
from aip.client.cli import main
from aip.client.runs import RunFile
from aip.client.server import Server
from served import Served

pytestmark = pytest.mark.skipif(not relate.available(), reason=relate.INSTALL_HINT)

AGENT = example_dir("billing-support-agent")        # triage is a Task_Agent: runs with no model
OTHER = example_dir("billing-support")              # a different procedure (billing_support)
ANGRY = "This is the THIRD time you have double charged me. Fix it today or I cancel."
BROKEN = 'import sys\nprint("bug: wrong field name", file=sys.stderr)\nsys.exit(1)\n'
FIXED = 'import json, sys\njson.dump({"ticket_id": 7, "queue": "tier2"}, sys.stdout)\n'


@pytest.fixture(autouse=True)
def no_env(monkeypatch):
    for name in ("AIP_DECISION_MODEL", "AIP_DECISION_MODEL_KEY", "TYPESAFE_API_KEY", "AIP_AGENT", "AIP_SESSION"):
        monkeypatch.delenv(name, raising=False)


def failed_run(tmp_path, client):
    """A run of a folder whose escalate script has a bug: it fails at `escalate`."""
    folder = tmp_path / "billing-support-agent"
    shutil.copytree(AGENT, folder)
    (folder / "scripts" / "escalate.py").write_text(BROKEN)
    paused = client.run(folder, {"message": ANGRY}, workdir=tmp_path)
    with pytest.raises(aip.RunError) as failed:
        client.resume(paused, {"billing": True, "tone": "angry"})
    assert (failed.value.kind, failed.value.step) == ("script_failed", "escalate")
    return folder, failed.value


def test_a_failed_run_continues_on_the_corrected_folder_and_the_move_is_recorded(tmp_path):
    client = aip.Client(agent="tests")
    folder, error = failed_run(tmp_path, client)
    old = RunFile.load(error.run_file)
    (folder / "scripts" / "escalate.py").write_text(FIXED)          # the fix is in the procedure's own folder
    with pytest.raises(aip.RunError) as same:
        client.resume(error)                                        # a plain retry runs the pinned, broken script
    assert same.value.kind == "script_failed"
    done = client.resume(error, to=folder)
    assert isinstance(done, aip.Done) and done.result["ticket_id"] == 7
    moved = RunFile.load(error.run_file)
    assert moved.bundle_id != old.bundle_id and moved.run["status"] == "done"
    [move] = moved.run["moves"]
    assert (move["from"], move["to"], move["position"]) == (old.bundle_id, moved.bundle_id, "step:escalate")
    steps = [e["step"] for e in moved.run["history"]]
    assert steps == ["start", "triage", "by_tone", "escalate", "end"]
    assert move["entries"] == 3, "start, triage and by_tone ran on the old bundle; escalate onwards on the new one"
    assert move["at"] and move["target"] == str(folder.resolve())


def test_a_move_is_refused_for_another_procedure_and_changes_nothing(tmp_path):
    client = aip.Client(agent="tests")
    _folder, error = failed_run(tmp_path, client)
    before = json.loads(error.run_file.read_text())
    with pytest.raises(aip.RunError) as refused:
        client.resume(error, to=OTHER)
    assert (refused.value.kind, refused.value.resumable) == ("invalid_input", True)
    assert "billing_support" in refused.value.message and "billing_support_agent" in refused.value.message
    assert json.loads(error.run_file.read_text())["bundle_id"] == before["bundle_id"]
    assert "moves" not in json.loads(error.run_file.read_text())["run"]


def test_a_move_is_refused_when_the_step_the_run_stands_at_is_gone(tmp_path):
    client = aip.Client(agent="tests")
    folder, error = failed_run(tmp_path, client)
    renamed = tmp_path / "renamed" / "billing-support-agent"
    shutil.copytree(folder, renamed)
    source = renamed / "procedure.aip"
    source.write_text(source.read_text().replace("escalate", "open_ticket").replace("scripts/open_ticket.py", "scripts/escalate.py"))
    with pytest.raises(aip.RunError) as refused:
        client.resume(error, to=renamed)
    assert refused.value.kind == "invalid_input" and "step:escalate" in refused.value.message
    assert RunFile.load(error.run_file).bundle_id == RunFile.load(error.run_file).run["bundle_id"]
    assert "moves" not in RunFile.load(error.run_file).run


def test_a_finished_run_is_not_moved(tmp_path):
    client = aip.Client(agent="tests")
    folder, error = failed_run(tmp_path, client)
    (folder / "scripts" / "escalate.py").write_text(FIXED)
    done = client.resume(error, to=folder)
    with pytest.raises(aip.RunError) as refused:
        client.resume(done, to=folder)
    assert (refused.value.kind, refused.value.resumable) == ("not_paused", False)


def test_a_paused_run_moves_and_takes_its_answers_on_the_new_bundle(tmp_path):
    client = aip.Client(agent="tests")
    folder = tmp_path / "billing-support-agent"
    shutil.copytree(AGENT, folder)
    paused = client.run(folder, {"message": ANGRY}, workdir=tmp_path)
    (folder / "scripts" / "escalate.py").write_text(FIXED)
    done = client.resume(paused, {"billing": True, "tone": "angry"}, to=folder)
    assert isinstance(done, aip.Done)
    [move] = RunFile.load(paused.run_file).run["moves"]
    assert (move["position"], move["entries"]) == ("step:triage", 1)


def test_the_cli_takes_to(tmp_path):
    client = aip.Client(agent="tests")
    folder, error = failed_run(tmp_path, client)
    (folder / "scripts" / "escalate.py").write_text(FIXED)
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(["resume", error.run_id, "--to", str(folder)])
    assert code == 0, err.getvalue()
    assert json.loads(out.getvalue())["done"] is True


def test_on_a_server_earlier_entries_stay_on_the_bundle_they_ran_on(tmp_path):
    server = Served(token_names={"secret": "zach"})
    try:
        client = aip.Client(Server("http://testserver", token="secret", session=server), agent="tests")
        folder, error = failed_run(tmp_path, client)
        old = RunFile.load(error.run_file).bundle_id
        (folder / "scripts" / "escalate.py").write_text(FIXED)
        done = client.resume(error, to=folder)
        new = RunFile.load(error.run_file).bundle_id
        assert done.recorded is True
        rows = server.backend.graph.read("MATCH (e:Entry {run_id: $r})-[:AT]->(s) RETURN e.step AS step, s.bundle_id AS bundle "
                                 "ORDER BY e.seq", r=done.run_id)
        assert [(r["step"], r["bundle"]) for r in rows] == [("start", old), ("triage", old), ("by_tone", old),
                                                            ("escalate", new), ("end", new)]
        bundles = server.backend.graph.read("MATCH (:Run {run_id: $r})-[:OF]->(b:Bundle) RETURN b.bundle_id AS b", r=done.run_id)
        assert {r["b"] for r in bundles} == {old, new}, "the run is linked to both bundles"
        assert server.runs[done.run_id]["moves"][0]["to"] == new
    finally:
        server.close()

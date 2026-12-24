"""A store with something in every corner, for the tests that read it back: three procedures
published, one run as a draft, and one run of each kind the record distinguishes.

    fired     billing_support by name; the model is unsure of the tone (0.6), the route's check fires, a ticket is opened
    calm      billing_support by name; the model is sure, the agent drafts the reply
    agent     billing_support_agent by name; the agent classifies, its answer steers the route
    policy    fixed-policy from its folder (a draft); the aggregate fails once, the agent fixes, the loop exits on `Until`
    capped    fixed-policy again; the model never passes it, the loop hits its cap and the run fails
    batched   dynamic_policy by name; three policies checked in one model call per pass, one fails until fixed

`teams` is a second store, for the tests of who may audit what: the same procedures under the
names of two teams, `lending_...` and `hr_...`, with runs of both, so that every audit query has
rows about each team (it says which runs it makes).
"""

from __future__ import annotations

import shutil
from pathlib import Path

import aip
from aip.client.server import Server
from aip.compiler import example_dir
from served import BillingModel, Model

CALM = "I was charged twice for March. Could you check?"
POLICIES = ["be polite", "be short", "use no names"]
PUBLISHED = ("billing-support", "billing-support-agent", "dynamic-policy")


def client(served, model=None, token: str | None = "secret", agent: str = "tests") -> aip.Client:
    return aip.Client(Server("http://testserver", token=token, session=served), decision_client=model, agent=agent)


def record(served, workdir: Path) -> dict[str, str]:
    """Publish and run; the run id of each scene by its name."""
    ids: dict[str, str] = {}
    for name in PUBLISHED:
        client(served).publish(example_dir(name))

    done = client(served, BillingModel(0.6), agent="claude").run("billing_support", {"message": CALM}, workdir=workdir, session="s1")
    ids["fired"] = done.run_id

    paused = client(served, BillingModel(0.95), agent="claude").run("billing_support", {"message": CALM}, workdir=workdir, session="s1")
    ids["calm"] = client(served, agent="claude").resume(paused, {"reply": "Refunded within 5 business days."}).run_id

    c = client(served, agent="codex")
    paused = c.run("billing_support_agent", {"message": CALM}, workdir=workdir, session="s2")
    ids["agent"] = c.resume(paused, {"billing": True, "tone": "angry"}).run_id

    c = client(served, Model(lambda state, _: 0.9 if state["work"].endswith("!") else 0.6), agent="codex")
    paused = c.run(example_dir("fixed-policy"), {"request": "a welcome note"}, workdir=workdir, session="s2")
    paused = c.resume(paused, {"work": "Welcome"})
    ids["policy"] = c.resume(paused, {"work": "Welcome!"}).run_id

    c = client(served, Model(0.3), agent="codex")
    paused = c.run(example_dir("fixed-policy"), {"request": "a welcome note"}, workdir=workdir)
    try:
        for _ in range(4):
            paused = c.resume(paused, {"work": "Welcome"})
    except aip.RunError as failed:
        assert failed.kind == "loop_cap", failed
        ids["capped"] = failed.run_id

    model = Model(lambda state, instruction: 0.2 if "short" in instruction and "fixed" not in state["work"] else 0.95)
    c = client(served, model, token="runner", agent="tests")
    paused = c.run("dynamic_policy", {"task": "write a note", "policies": POLICIES}, workdir=workdir)
    paused = c.resume(paused, {"work": "a draft"})
    ids["batched"] = c.resume(paused, {"work": "a fixed draft"}).run_id
    assert set(ids) == {"fired", "calm", "agent", "policy", "capped", "batched"}, ids
    return ids


TEAMS = ("lending", "hr")
ECHO = """Procedure {name}
  "Hand a note back as it came."

Start "A note." {{
  note: string "The note."
  Next_Step end
}}

End "The note, unchanged." {{
  Read note
}}
"""


def renamed(example: str, name: str, workdir: Path) -> Path:
    """The folder of an example whose procedure is called `name`."""
    folder = workdir / "teams" / name
    shutil.copytree(example_dir(example), folder)
    source = folder / "procedure.aip"
    text = source.read_text(encoding="utf-8")
    was = f"Procedure {example.replace('-', '_')}\n"
    assert text.count(was) == 1, example
    source.write_text(text.replace(was, f"Procedure {name}\n"), encoding="utf-8")
    return folder


def teams(served, workdir: Path, token: str | None = "secret") -> dict[str, list[str]]:
    """Publish and run the examples once for each of `TEAMS`, as `<team>_billing_support` and so
    on, with `token` (someone who may publish and run everything); the names of each team's
    procedures. For each team, every audit query then has a row:

        <team>_billing_support        published; one run whose route's check fires (the model is unsure)
        <team>_billing_support_agent  published; one run the agent answers, reporting its work; then a draft
                                      of the same name whose script fails, and a run that stands failed at it
        <team>_fixed_policy           a draft; one run whose aggregate fails once and whose loop goes round twice
        <team>_dynamic_policy         published; one run through its For
        <team>_echo                   published, never run; its result is its input
    """
    def c(model=None, agent: str = "tests") -> aip.Client:
        return client(served, model, token=token, agent=agent)

    names: dict[str, list[str]] = {}
    for team in TEAMS:
        billing, agent, fixed, dynamic, echo = (f"{team}_{n}" for n in ("billing_support", "billing_support_agent", "fixed_policy",
                                                                           "dynamic_policy", "echo"))
        for example, name in (("billing-support", billing), ("billing-support-agent", agent), ("dynamic-policy", dynamic)):
            c().publish(renamed(example, name, workdir))
        folder = workdir / "teams" / echo
        folder.mkdir(parents=True)
        (folder / "procedure.aip").write_text(ECHO.format(name=echo), encoding="utf-8")
        c().publish(folder)

        c(BillingModel(0.6), agent="claude").run(billing, {"message": CALM}, workdir=workdir, session=team)

        paused = c(agent="codex").run(agent, {"message": CALM}, workdir=workdir, session=team)
        paused = c(agent="codex").resume(paused, {"billing": True, "tone": "calm"}, work={"model": "gpt-x", "tool_calls": 2, "tokens": 900})
        c(agent="codex").resume(paused, {"reply": "Refunded within 5 business days."}, work={"model": "gpt-x", "tokens": 300})

        failing = workdir / "failing" / agent
        shutil.copytree(workdir / "teams" / agent, failing)
        (failing / "scripts" / "escalate.py").write_text("import sys\nprint('ticket service unreachable', file=sys.stderr)\nsys.exit(3)\n")
        paused = c(agent="codex").run(failing, {"message": CALM}, workdir=workdir, session=team)
        try:
            c(agent="codex").resume(paused, {"billing": True, "tone": "angry"})
            raise AssertionError("the script was to fail")
        except aip.RunError as failed:
            assert failed.kind == "script_failed", failed

        model = Model(lambda state, _: 0.9 if state["work"].endswith("!") else 0.6)
        paused = c(model, agent="codex").run(renamed("fixed-policy", fixed, workdir), {"request": "a welcome note"}, workdir=workdir)
        paused = c(model, agent="codex").resume(paused, {"work": "Welcome"})
        c(model, agent="codex").resume(paused, {"work": "Welcome!"})

        model = Model(lambda state, instruction: 0.2 if "short" in instruction and "fixed" not in state["work"] else 0.95)
        paused = c(model).run(dynamic, {"task": "write a note", "policies": POLICIES}, workdir=workdir)
        paused = c(model).resume(paused, {"work": "a draft"})
        c(model).resume(paused, {"work": "a fixed draft"})
        names[team] = sorted([billing, agent, fixed, dynamic, echo])
    return names

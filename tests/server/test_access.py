"""A server told to use an identity provider (`[access]`, `aip.server.access`), over each backend,
with the stand-in provider of `tests/provider.py`: who a pass says is calling, which passes are
refused and with what kind, keys rotated at the provider, and the config that turns it on.

Then what the roles in a pass allow: `may`, the pure function, and every call of the API asked
by a caller who has the role it needs and by one who has not (`lending_loan_review` and
`hr_onboarding` are the two procedures, the names their roles are matched against), what each
list holds for each caller, and what the client makes of a refusal."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

import aip
from aip.client.server import Server, ServerError
from aip.compiler import compile_folder, example_dir, write_bundle
from aip.server import access, audit
from aip.server.access import AUDIT, CHOOSE_ONE, DRAFT, PUBLISH, RUN, SEE, SIGN_IN, Access, AccessError, Caller, Verifier
from aip.server.app import Token, create_app
from aip.server.config import ConfigError, apply_config, read_config
from provider import AUDIENCE, ISSUER, Provider
from served import Served

EXAMPLE = example_dir("billing-support")


@pytest.fixture
def provider():
    provider = Provider()
    yield provider
    provider.close()


@pytest.fixture
def served(backend, provider):
    """The app over the backend, using the stand-in provider in place of tokens."""
    return Served(backend, access=provider.verifier())


def rl(tmp: Path) -> tuple[str, bytes]:
    bundle, diagnostics = compile_folder(EXAMPLE)
    assert bundle is not None, [str(d) for d in diagnostics]
    return bundle.id, write_bundle(bundle, tmp / "example.rl").read_bytes()


def run_of(bundle_id: str, run_id: str = "run-0001", **identity) -> dict:
    return {"run_id": run_id, "bundle_id": bundle_id, "name": "billing_support", "status": "done", "history": [],
            "started": "2026-12-23T09:00:00.000+00:00", "updated": "2026-12-23T09:00:01.000+00:00",
            "identity": {"agent": "claude", "session": "s1", **identity}}


def refused(reply, kind: str) -> str:
    """The reply is a 401 of this kind; its sentence."""
    assert reply.status_code == 401, reply.text
    error = reply.json()["error"]
    assert error["kind"] == kind, error
    return error["message"]


# ------------------------------------------------------------------- a good pass


def test_a_good_pass_is_accepted_and_its_name_is_on_the_run(served, provider, tmp_path):
    zach = provider.headers("zach", ["aip:publish", "aip:run:*"], sub="8f1c-zach")
    bundle_id, data = rl(tmp_path)
    assert served.request("POST", "/catalog", content=data, headers=zach).status_code == 200
    assert [e["name"] for e in served.request("GET", "/catalog", headers=zach).json()] == ["billing_support"]

    claimed = run_of(bundle_id, user="mallory", user_id="someone-else")
    reply = served.request("POST", "/runs", json=claimed, headers=zach)
    assert reply.status_code == 200, reply.text
    assert reply.json() == {"run_id": "run-0001", "user": "zach", "user_id": "8f1c-zach", "draft": False, "revision": "1"}
    stored = served.request("GET", "/runs/run-0001", headers=zach).json()
    assert stored["identity"] == {"agent": "claude", "session": "s1", "user": "zach", "user_id": "8f1c-zach"}, \
        "the user and the id are the pass's, whatever the client claimed"

    ana = provider.headers("ana", ["aip:run:*", "aip:audit:*"])
    served.request("POST", "/runs", json=run_of(bundle_id, "run-0002"), headers=ana)
    listed = served.request("GET", "/runs", headers=ana).json()
    assert {r["run_id"]: (r["identity"]["user"], r["identity"]["user_id"]) for r in listed} == \
        {"run-0001": ("zach", "8f1c-zach"), "run-0002": ("ana", "id-ana")}

    def runs(**params) -> set[str]:
        return {r["run_id"] for r in served.request("GET", "/runs", params=params, headers=ana).json()}
    assert runs(user="zach") == {"run-0001"} and runs(user="8f1c-zach") == {"run-0001"}, "a run is found by the name or by the id"
    assert runs(user="id-ana") == {"run-0002"} and runs(user="nobody") == set()
    for user, found in (("zach", ["run-0001"]), ("8f1c-zach", ["run-0001"]), ("nobody", [])):
        window = served.store.graph.read(audit.WINDOW + "RETURN r.run_id AS run_id", **audit.parameters(served.store, user=user))
        assert [row["run_id"] for row in window] == found, "the audit queries look at the runs the same filter finds"

    exported = served.request("GET", "/export/runs", params={"user": "8f1c-zach"}, headers=ana)
    assert exported.status_code == 200 and exported.headers["X-AIP-Runs"] == "1"
    from aip.compiler import relate
    from aip.server.backends.relate import ConnectionGraph
    from aip.server.store import Store

    path = tmp_path / "runs.rl"
    path.write_bytes(exported.content)
    with relate.open(path, read_only=True) as conn:
        assert Store(ConnectionGraph(conn)).run("run-0001")["identity"]["user_id"] == "8f1c-zach", "an export keeps the id"


def test_the_user_is_the_username_else_the_email_else_the_subject(provider):
    verifier = provider.verifier()
    assert verifier.verify(provider.sign("zach", sub="42")) == Caller(user="zach", user_id="42")
    by_email = provider.sign("zach", sub="42", claims={"preferred_username": None, "email": "zach@example.com"})
    assert verifier.verify(by_email) == Caller(user="zach@example.com", user_id="42")
    by_sub = provider.sign("zach", sub="42", claims={"preferred_username": None})
    assert verifier.verify(by_sub) == Caller(user="42", user_id="42"), "a service account may have neither"


def test_roles_are_read_from_the_claim_and_mapped(provider):
    assert provider.verifier().verify(provider.sign("zach")).roles == frozenset()
    roles = ["aip:publish", "aip:run:lending_*", "something-else"]
    assert provider.verifier().verify(provider.sign("zach", roles)).roles == frozenset(roles), "`roles` unless the config says"

    keycloak = provider.verifier(roles_claim="resource_access.aip.roles", roles={"aip-run-lending": "aip:run:lending_*"})
    token = provider.sign("zach", ["aip-run-lending", "aip:publish"], roles_claim="resource_access.aip.roles")
    assert keycloak.verify(token).roles == {"aip:run:lending_*", "aip:publish"}, "a mapped name is AIP's, any other is read as it is"
    assert keycloak.verify(provider.sign("zach", ["aip:publish"])).roles == frozenset(), "roles under another claim are not read"

    okta = provider.verifier(roles_claim="groups")
    assert okta.verify(provider.sign("zach", claims={"groups": "aip:publish aip:audit:*"})).roles == {"aip:publish", "aip:audit:*"}
    assert okta.verify(provider.sign("zach", claims={"groups": {"not": "a list"}})).roles == frozenset()


# ---------------------------------------------------------------- refused passes


def test_no_pass_is_refused_with_how_to_sign_in(served, provider):
    for method, path in (("GET", "/catalog"), ("GET", "/runs"), ("GET", "/audit"), ("POST", "/runs"), ("POST", "/catalog")):
        assert refused(served.request(method, path), "missing_token") == "this server uses an identity provider; run `aip login`"
    assert SIGN_IN == "this server uses an identity provider; run `aip login`"
    assert refused(served.request("GET", "/catalog", headers={"Authorization": "Basic abc"}), "missing_token") == SIGN_IN
    assert provider.fetched == [], "a call with no pass never reaches the provider"


def test_a_loopback_caller_needs_a_pass_too(backend, provider):
    from fastapi.testclient import TestClient

    app = create_app(backend, access=provider.verifier(), localhost_open=True, builtins=False)
    local = TestClient(app, client=("127.0.0.1", 50000))
    assert refused(local.get("/catalog"), "missing_token") == SIGN_IN
    assert local.get("/catalog", headers=provider.headers()).status_code == 200


def test_an_expired_pass_is_refused(served, provider):
    message = refused(served.request("GET", "/catalog", headers=provider.headers(expires_in=-60)), "expired_token")
    assert "expired" in message and "aip login" in message


def test_a_pass_from_another_issuer_is_refused(served, provider):
    elsewhere = provider.headers(issuer="https://id.elsewhere.test")
    assert ISSUER in refused(served.request("GET", "/catalog", headers=elsewhere), "invalid_token")

    other = Provider(issuer="https://id.elsewhere.test")     # a real other provider: its own issuer and its own key
    message = refused(served.request("GET", "/catalog", headers=other.headers()), "invalid_token")
    assert "does not publish" in message, message


def test_a_pass_for_another_audience_is_refused(served, provider):
    message = refused(served.request("GET", "/catalog", headers=provider.headers(audience="another-app")), "invalid_token")
    assert "another application" in message and repr(AUDIENCE) in message
    both = provider.headers(audience=["another-app", AUDIENCE])
    assert served.request("GET", "/catalog", headers=both).status_code == 200, "a pass may name several audiences"


def test_a_pass_signed_by_an_unknown_key_is_refused(served, provider):
    from provider import Key

    stranger = Key()
    message = refused(served.request("GET", "/catalog", headers=provider.headers(key=stranger)), "invalid_token")
    assert "does not publish" in message
    forged = Key(kid=provider.key.kid)                       # the provider's key id over someone else's key
    message = refused(served.request("GET", "/catalog", headers=provider.headers(key=forged)), "invalid_token")
    assert "signature" in message


def test_a_pass_that_is_not_one_is_refused(served, provider):
    import jwt

    assert "not a pass" in refused(served.request("GET", "/catalog", headers={"Authorization": "Bearer secret"}), "invalid_token")
    shared = jwt.encode({"iss": ISSUER, "aud": AUDIENCE, "sub": "x", "exp": 4102444800}, "a-shared-secret-of-32-bytes-or-more", algorithm="HS256")
    assert "HS256" in refused(served.request("GET", "/catalog", headers={"Authorization": f"Bearer {shared}"}), "invalid_token")
    unsigned = jwt.encode({"iss": ISSUER, "aud": AUDIENCE, "sub": "x", "exp": 4102444800}, None, algorithm="none")
    assert "none" in refused(served.request("GET", "/catalog", headers={"Authorization": f"Bearer {unsigned}"}), "invalid_token")
    for claim in ("exp", "sub", "aud", "iss"):
        without = provider.headers(claims={claim: None})
        assert repr(claim) in refused(served.request("GET", "/catalog", headers=without), "invalid_token"), claim


# ------------------------------------------------------------------------- keys


def test_a_key_rotated_at_the_provider_is_picked_up_without_a_restart(served, provider):
    before = provider.headers("zach")
    assert served.request("GET", "/catalog", headers=before).status_code == 200
    assert len(provider.fetched) == 2, "the discovery document, then the keys"
    assert served.request("GET", "/catalog", headers=provider.headers("ana")).status_code == 200
    assert len(provider.fetched) == 2, "the keys are kept: no fetch for a key the server has"

    provider.rotate()
    assert served.request("GET", "/catalog", headers=provider.headers("zach")).status_code == 200, "the same app, the new key"
    assert len(provider.fetched) == 4
    message = refused(served.request("GET", "/catalog", headers=before), "invalid_token")
    assert "does not publish" in message, "a pass signed with the key the provider withdrew is no longer accepted"

    old = provider.key
    provider.rotate(keep_old=True)
    assert served.request("GET", "/catalog", headers=provider.headers("zach")).status_code == 200
    assert served.request("GET", "/catalog", headers=provider.headers("zach", key=old)).status_code == 200, "both published keys are good"


def test_unknown_keys_do_not_make_the_server_fetch_on_every_call(provider):
    from provider import Key

    now = [1000.0]
    verifier = Verifier(provider.access(), fetch=provider.fetch, clock=lambda: now[0])
    verifier.verify(provider.sign())
    assert len(provider.fetched) == 2
    for _ in range(5):
        with pytest.raises(AccessError):
            verifier.verify(provider.sign(key=Key()))
    assert len(provider.fetched) == 2, "the keys were fetched a moment ago"
    provider.rotate()
    with pytest.raises(AccessError):
        verifier.verify(provider.sign())
    now[0] += 11
    assert verifier.verify(provider.sign()).user == "zach", "and are fetched again once the wait is over"
    assert len(provider.fetched) == 4


def test_a_provider_that_cannot_be_reached_is_said_so(served, provider):
    provider.down = True
    reply = served.request("GET", "/catalog", headers=provider.headers())
    assert reply.status_code == 503 and reply.json()["error"]["kind"] == "identity_provider_unreachable", reply.text
    assert ISSUER in reply.json()["error"]["message"]
    provider.down = False
    assert served.request("GET", "/catalog", headers=provider.headers()).status_code == 200, "it is asked again on the next call"
    provider.down = True
    assert served.request("GET", "/catalog", headers=provider.headers()).status_code == 200, "and a key the server has needs no provider"


def test_the_keys_are_fetched_over_http(backend):
    """The real fetch, against the stand-in answering on a loopback port."""
    provider = Provider()
    try:
        issuer = provider.serve()
        served = Served(backend, access=provider.access())
        assert served.request("GET", "/catalog", headers=provider.headers()).status_code == 200
        assert provider.fetched == [f"{issuer}/.well-known/openid-configuration", f"{issuer}/keys"]
        provider.rotate()
        assert served.request("GET", "/catalog", headers=provider.headers()).status_code == 401, "within the wait, the new key is unknown"
    finally:
        provider.close()


# ----------------------------------------------------------------------- health


def test_health_says_where_to_sign_in_only_on_such_a_server(backend, provider):
    with_provider = Served(backend, access=provider.verifier())
    health = with_provider.request("GET", "/health")
    assert health.status_code == 200, "health needs no pass"
    assert health.json()["access"] == {"issuer": ISSUER, "client_id": AUDIENCE}, "the audience is the application to sign in as"
    assert set(health.json()) == {"aip", "language", "backend", "local", "access"}

    named = Served(backend, access=provider.verifier(client_id="aip-cli"))
    assert named.request("GET", "/health").json()["access"] == {"issuer": ISSUER, "client_id": "aip-cli"}

    for other in (Served(backend), Served(backend, token_names={"secret": "zach"})):
        assert set(other.request("GET", "/health").json()) - {"store"} == {"aip", "language", "backend", "local"}, "an open server and one with tokens say nothing"


def test_health_says_where_the_store_is_to_a_caller_who_may_read(backend, provider):
    """`store` of `GET /health`: for whoever would pass the read check, in each of the three
    states, and for nobody else. A stranger gets the answer they always got, and no error."""
    from fastapi.testclient import TestClient

    from aip.server.app import READ, Token

    rest = {"aip", "language", "backend", "local"}
    where = backend.location
    assert where and (where == ":memory:" if backend.kind == "relate" else "://" in where and "@" not in where)

    health = Served(backend).request("GET", "/health")                           # open: anyone may read
    assert health.status_code == 200 and set(health.json()) == rest | {"store"} and health.json()["store"] == where

    tokens = Served(backend, token_names={"secret": "zach"}, tokens={"reader": Token(frozenset({READ})), "writer": Token(frozenset({"run"}))})
    for bearer, told in (("secret", True), ("reader", True), ("writer", False), ("wrong", False), (None, False)):
        health = tokens.request("GET", "/health", headers={"Authorization": f"Bearer {bearer}"} if bearer else {})
        assert health.status_code == 200, f"{bearer}: health refuses nobody"
        assert set(health.json()) == (rest | {"store"} if told else rest), bearer
    assert tokens.request("GET", "/health", headers=provider.headers()).json().get("store") is None, "a pass is not a token"
    loopback = Served(backend, token_names={"secret": "zach"})                   # a loopback caller needs no token there
    loopback.http = TestClient(loopback.app, client=("127.0.0.1", 50000))
    assert loopback.request("GET", "/health").json()["store"] == where
    closed = Served(backend, token_names={"secret": "zach"}, localhost_open=False)
    closed.http = TestClient(closed.app, client=("127.0.0.1", 50000))
    assert "store" not in closed.request("GET", "/health").json(), "--no-localhost: loopback needs the token too"

    with_provider = Served(backend, access=provider.verifier())
    signed_in = with_provider.request("GET", "/health", headers=provider.headers("ana", []))
    assert signed_in.status_code == 200 and signed_in.json()["store"] == where, "anyone signed in, whatever their roles"
    assert set(signed_in.json()) == rest | {"access", "store"}
    for headers in ({}, {"Authorization": "Bearer secret"}, provider.headers("ana", ["aip:publish"], expires_in=-60)):
        stranger = with_provider.request("GET", "/health", headers=headers)
        assert stranger.status_code == 200 and set(stranger.json()) == rest | {"access"}, headers
    loopback = Served(backend, access=provider.verifier())
    loopback.http = TestClient(loopback.app, client=("127.0.0.1", 50000))
    assert "store" not in loopback.request("GET", "/health").json(), "loopback callers need a pass too"


def test_where_a_store_is_never_names_the_user_or_the_password(tmp_path):
    from aip.server.backends import described
    from aip.server.backends.neo4j import Connection
    from aip.server.backends.relate import RelateBackend

    def where(uri: str, database: str = "neo4j") -> str:
        return Connection(uri=uri, user="neo4j-user", password="s3cret-pw", database=database).location

    assert where("bolt://127.0.0.1:7695") == "bolt://127.0.0.1:7695"
    assert where("neo4j+s://abcd1234.databases.neo4j.io") == "neo4j+s://abcd1234.databases.neo4j.io"
    assert where("neo4j://db.example.com:7687", "lending") == "neo4j://db.example.com:7687, database lending"
    assert where("bolt://[::1]:7687") == "bolt://[::1]:7687"
    for uri in ("bolt://ana:hunter2@db.example.com:7687", "neo4j+s://ana:hun@ter2@db.example.com:7687/x?policy=eu",
                "bolt://ana:hun/ter2@db.example.com:7687#frag", "bolt://ana@db.example.com:7687"):
        said = where(uri, "lending")
        assert said == f"{uri.partition('://')[0]}://db.example.com:7687, database lending", uri
        assert not any(secret in said for secret in ("ana", "hun", "ter2", "neo4j-user", "s3cret-pw", "@")), said
    assert described("neo4j", where("bolt://ana:hunter2@127.0.0.1:7695")) == "neo4j at bolt://127.0.0.1:7695"

    with RelateBackend(tmp_path / "store.rl") as relate:
        assert relate.location == str(tmp_path / "store.rl") and described("relate", relate.location) == f"relate file {tmp_path / 'store.rl'}"
    assert described("relate", ":memory:") == "relate, in memory"


def test_a_token_is_not_a_pass_and_a_pass_is_not_a_token(backend, provider):
    tokens = Served(backend, token_names={"secret": "zach"}, localhost_open=False)
    assert refused(tokens.request("GET", "/catalog", headers=provider.headers()), "invalid_token") == "the bearer token is not recognised"
    assert refused(tokens.request("GET", "/catalog"), "missing_token") == "a bearer token is required"


# ----------------------------------------------------------------------- config


CONFIG = """
[access]
issuer = "https://id.example.com/realms/acme"
audience = "aip"
"""


def config(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "aip-server.toml"
    path.write_text(text)
    return path


def test_the_access_table_is_read(tmp_path):
    defaults = apply_config(read_config(config(tmp_path, CONFIG)), {})
    assert defaults == {"access": Access(issuer="https://id.example.com/realms/acme", audience="aip")}
    assert defaults["access"].roles_claim == "roles" and defaults["access"].about() == \
        {"issuer": "https://id.example.com/realms/acme", "client_id": "aip"}

    full = CONFIG + 'client_id = "aip-cli"\nroles_claim = "resource_access.aip.roles"\n\n[access.roles]\n"aip-run-lending" = "aip:run:lending_*"\n'
    access = apply_config(read_config(config(tmp_path, full)), {})["access"]
    assert access == Access(issuer="https://id.example.com/realms/acme", audience="aip", client_id="aip-cli",
                            roles_claim="resource_access.aip.roles", roles={"aip-run-lending": "aip:run:lending_*"})
    assert "access" not in apply_config(read_config(config(tmp_path, "[server]\nport = 9000\n")), {})


@pytest.mark.parametrize("tokens", ['[server]\ntoken = "t"\n', '[server]\nread_token = "r"\n', '[tokens]\nzach = "z"\n'])
def test_a_config_with_an_issuer_and_a_token_is_refused(tmp_path, tokens):
    with pytest.raises(ConfigError) as refusal:
        read_config(config(tmp_path, tokens + CONFIG))
    assert CHOOSE_ONE in str(refusal.value) and "choose one" in CHOOSE_ONE
    assert "\n" not in str(refusal.value), "one sentence"


def test_a_server_is_not_built_with_both(backend, provider):
    with pytest.raises(ValueError, match="choose one"):
        create_app(backend, tokens={"secret": Token()}, access=provider.access(), builtins=False)


def test_aip_server_refuses_a_token_flag_beside_the_issuer(tmp_path, capsys):
    from aip.client.cli import main

    code = main(["server", "--config", str(config(tmp_path, CONFIG)), "--path", str(tmp_path / "store.rl"), "--token", "t"])
    assert code == 1 and CHOOSE_ONE in capsys.readouterr().err


@pytest.mark.parametrize("text, said", [
    ('[access]\naudience = "aip"\n', "needs `issuer`"),
    ('[access]\nissuer = "https://id.example.com"\n', "access.audience is required"),
    ('[access]\nissuer = "id.example.com"\naudience = "aip"\n', "https://"),
    ('[access]\nissuer = "https://id.example.com"\naudience = "aip"\nroles_claim = 3\n', "access.roles_claim must be text"),
    ('[access]\nissuer = "https://id.example.com"\naudience = "aip"\nsecret = "x"\n', "unknown key access.secret"),
    ('[access]\nissuer = "https://id.example.com"\naudience = "aip"\n[access.roles]\n"a" = 1\n', "[access.roles] is one"),
])
def test_an_access_table_that_cannot_be_used_is_refused(tmp_path, text, said):
    with pytest.raises(ConfigError) as refusal:
        read_config(config(tmp_path, text))
    assert said in str(refusal.value), str(refusal.value)


# ------------------------------------------------------------- what a role allows

LENDING, HR = "lending_loan_review", "hr_onboarding"
SHIPPED = ["assist", "build_procedure", "edit_procedure", "make_procedure"]
_NAMED: dict[str, tuple[str, bytes]] = {}


def folder_of(name: str, tmp: Path, wording: str = "") -> Path:
    """A program directory whose procedure is called `name`: the agent example, renamed (and
    with `wording`, reworded: the same name, another bundle)."""
    folder = tmp / "named" / (name + wording) / name
    if not folder.exists():
        shutil.copytree(example_dir("billing-support-agent"), folder)
        source = folder / "procedure.aip"
        text = source.read_text(encoding="utf-8")
        assert "Procedure billing_support_agent" in text and "Turn an inbound billing message" in text
        text = text.replace("Procedure billing_support_agent", f"Procedure {name}", 1)
        source.write_text(text.replace("Turn an inbound billing message", f"Turn an inbound{wording} billing message", 1), encoding="utf-8")
    return folder


def named(name: str, tmp: Path, wording: str = "") -> tuple[str, bytes]:
    """The bundle id and the `.rl` bytes of a procedure called `name`."""
    if (name, wording) not in _NAMED:
        bundle, diagnostics = compile_folder(folder_of(name, tmp, wording))
        assert bundle is not None and bundle.name == name, [str(d) for d in diagnostics]
        _NAMED[name, wording] = bundle.id, write_bundle(bundle, tmp / f"{name}{wording}.rl").read_bytes()
    return _NAMED[name, wording]


def posted(bundle_id: str, run_id: str, name: str) -> dict:
    return {**run_of(bundle_id, run_id), "name": name}


def forbidden(reply, *said: str) -> str:
    """The reply is a 403 `forbidden` whose sentence says each of `said`; the sentence."""
    assert reply.status_code == 403, (reply.status_code, reply.text)
    error = reply.json()["error"]
    assert error["kind"] == "forbidden", error
    for words in said:
        assert words in error["message"], error["message"]
    return error["message"]


class World:
    """A server with an identity provider holding `lending_loan_review` and `hr_onboarding`,
    one run of each by `rita` (who may run everything), and the callers the tests ask as."""

    def __init__(self, backend, provider, tmp: Path, builtins: bool = False):
        self.provider, self.tmp = provider, tmp
        self.served = Served(backend, access=provider.verifier(), builtins=builtins)
        self.ids = {}
        for name in (LENDING, HR):
            self.ids[name], data = named(name, tmp)
            assert self.call("POST", "/catalog", self.publisher, content=data).status_code == 200
        for run_id, name in (("run-lending-rita", LENDING), ("run-hr-rita", HR)):
            assert self.call("POST", "/runs", self.as_("rita", "aip:run:*"), json=posted(self.ids[name], run_id, name)).status_code == 200

    def as_(self, user: str, *roles: str) -> dict[str, str]:
        return self.provider.headers(user, list(roles))

    publisher = property(lambda self: self.as_("pat", "aip:publish"))
    runner = property(lambda self: self.as_("ravi", "aip:run:lending_*"))          # of the lending procedures
    auditor = property(lambda self: self.as_("ada", "aip:audit:lending_*"))
    nobody = property(lambda self: self.as_("nora"))                                # signed in, no AIP role
    others = property(lambda self: self.as_("otto", "aip:run:hr_*", "aip:audit:hr_*"))   # every role but on lending, and no publish

    def call(self, method: str, path: str, headers: dict[str, str], **how):
        return self.served.request(method, path, headers=headers, **how)

    def names(self, path: str, headers: dict[str, str], **params) -> list[str]:
        reply = self.call("GET", path, headers, params=params)
        assert reply.status_code == 200, reply.text
        return sorted({row["name"] for row in reply.json()})

    def runs(self, headers: dict[str, str], **params) -> set[str]:
        reply = self.call("GET", "/runs", headers, params=params)
        assert reply.status_code == 200, reply.text
        return {row["run_id"] for row in reply.json()}


@pytest.fixture
def world(backend, provider, tmp_path):
    return World(backend, provider, tmp_path)


def test_the_pure_function():
    from aip.server.builtins import builtin_files

    assert sorted(access.BUILTINS) == sorted(p.stem for p in builtin_files()) == SHIPPED, "the built-ins it knows by name are the ones shipped"
    assert access.covers("lending_*", LENDING) and access.covers("*", LENDING) and access.covers(LENDING, LENDING)
    assert access.covers("lending_*", "lending_") and access.covers("*_review", LENDING) and access.covers("l*_*w", LENDING)
    assert not access.covers("lending_*", HR) and not access.covers("lending", LENDING) and not access.covers("", LENDING)
    assert not access.covers("lending.loan_review", LENDING) and not access.covers("LENDING_*", LENDING), "`*` is the only wildcard"

    def caller(*roles: str) -> Caller:
        return Caller("zach", "id-zach", frozenset(roles))
    runner, auditor, publisher, nobody = caller("aip:run:lending_*"), caller("aip:audit:lending_*"), caller("aip:publish"), caller()
    allowed = {(who, action, name): access.may(c, action, name)
               for who, c in (("runner", runner), ("auditor", auditor), ("publisher", publisher), ("nobody", nobody))
               for action in (SEE, RUN, DRAFT, AUDIT) for name in (LENDING, HR, "assist")}
    assert {key for key, yes in allowed.items() if yes} == {
        ("runner", SEE, LENDING), ("runner", RUN, LENDING), ("runner", DRAFT, LENDING), ("runner", SEE, "assist"), ("runner", RUN, "assist"),
        ("auditor", SEE, LENDING), ("auditor", AUDIT, LENDING), ("auditor", SEE, "assist"), ("auditor", RUN, "assist"),
        ("publisher", SEE, LENDING), ("publisher", SEE, HR), ("publisher", SEE, "assist"), ("publisher", RUN, "assist"),
        ("nobody", SEE, "assist"), ("nobody", RUN, "assist")}
    assert [access.may(c, PUBLISH) for c in (runner, auditor, publisher, nobody)] == [False, False, True, False]
    both = caller("aip:run:hr_onboarding", "aip:audit:*", "aip:run:", "run:lending_*", "something-else")
    assert access.may(both, RUN, HR) and access.may(both, AUDIT, LENDING) and not access.may(both, RUN, LENDING), "roles add up"
    assert access.patterns(both, access.RUN_ROLE) == ("hr_onboarding",) and access.patterns(both, access.AUDIT_ROLE) == ("*",)
    assert access.permitted(both, AUDIT, [HR, LENDING]) == [HR, LENDING] and access.permitted(runner, RUN, [HR, LENDING, "assist"]) == [LENDING, "assist"]

    assert access.refusal(nobody, RUN, LENDING) == ("zach may not record a run of the procedure 'lending_loan_review': that needs the role "
                                                    "`aip:run:lending_loan_review` (or one whose pattern covers that name, such as `aip:run:lending_*`)")
    assert "`aip:audit:assist` (or one whose pattern covers that name, such as `aip:audit:*`)" in access.refusal(nobody, AUDIT, "assist")
    assert access.refusal(nobody, PUBLISH) == "zach may not publish, pin or retire a procedure: that needs the role `aip:publish`"
    assert access.needs(SEE, HR) == ["aip:run:hr_onboarding", "aip:audit:hr_onboarding", "aip:publish"] and access.needs(PUBLISH) == ["aip:publish"]


def test_health_needs_nothing(world):
    assert world.served.request("GET", "/health").status_code == 200


def test_whoami_is_who_the_server_takes_the_caller_for(world, backend, provider):
    """`GET /whoami`: a pass, and the answer is the name, the id and the AIP roles the server read from it,
    after the claim it was told to read and its map; on any other server there are no roles to say, and
    `scopes` is what the token allows."""
    refused(world.served.request("GET", "/whoami"), "missing_token")
    assert world.call("GET", "/whoami", world.runner).json() == {"user": "ravi", "user_id": "id-ravi", "roles": ["aip:run:lending_*"], "scopes": None}
    assert world.call("GET", "/whoami", world.nobody).json() == {"user": "nora", "user_id": "id-nora", "roles": [], "scopes": None}
    both = world.as_("otto", "aip:run:hr_*", "aip:audit:hr_*", "billing-admin")
    assert world.call("GET", "/whoami", both).json()["roles"] == ["aip:audit:hr_*", "aip:run:hr_*"], "the AIP roles, in order"

    mapped = Served(backend, access=provider.verifier(roles_claim="resource_access.aip.roles", roles={"aip-run-lending": "aip:run:lending_*"}))
    headers = provider.headers("kim", ["aip:publish"], claims={"resource_access": {"aip": {"roles": ["aip-run-lending", "offline_access"]}}})
    assert mapped.request("GET", "/whoami", headers=headers).json() == {"user": "kim", "user_id": "id-kim", "roles": ["aip:run:lending_*"], "scopes": None}

    everything = ["publish", "read", "run"]
    assert Served(backend).request("GET", "/whoami").json() == {"user": None, "user_id": None, "roles": None, "scopes": everything}
    tokens = Served(backend, token_names={"secret": "zach"}, tokens={"reader": Token(frozenset({"read"}))})
    assert tokens.request("GET", "/whoami", headers={"Authorization": "Bearer reader"}).json() == {"user": None, "user_id": None, "roles": None, "scopes": ["read"]}
    assert tokens.request("GET", "/whoami", headers={"Authorization": "Bearer secret"}).json() == {"user": "zach", "user_id": None, "roles": None, "scopes": everything}
    assert tokens.request("GET", "/whoami", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert tokens.request("GET", "/whoami").status_code == 401


def test_the_lists_hold_what_the_caller_may_run_or_audit(world):
    """`GET /catalog`, `/catalog/search`, `/bundles`: signed in; the list is the caller's."""
    draft_id, draft = named(HR, world.tmp, " late")
    assert world.call("POST", "/bundles", world.others, content=draft).status_code == 200
    for path, params in (("/catalog", {}), ("/catalog/search", {"q": "billing message"}), ("/bundles", {})):
        refused(world.served.request("GET", path, params=params), "missing_token")
        assert world.names(path, world.runner, **params) == [LENDING], path
        assert world.names(path, world.auditor, **params) == [LENDING], path
        assert world.names(path, world.others, **params) == [HR], path
        assert world.names(path, world.publisher, **params) == [HR, LENDING], f"{path}: all of it for aip:publish"
        assert world.names(path, world.nobody, **params) == [], path
        assert world.names(path, world.as_("zoe", "aip:run:lending_*", "aip:audit:hr_onboarding"), **params) == [HR, LENDING]
    assert [b["bundle_id"] for b in world.call("GET", "/bundles", world.others, params={"drafts": True}).json()] == [draft_id]
    assert world.call("GET", "/bundles", world.runner, params={"drafts": True}).json() == []
    [hit] = world.call("GET", "/catalog/search", world.runner, params={"q": "billing message", "limit": 1}).json()
    assert hit["name"] == LENDING, "the limit counts what the caller may see"


def test_a_run_role_lists_and_fetches_its_procedures_and_no_others(world):
    """`GET /catalog/{ref}`, its `.rl`, its graph: run or audit on the name, or `aip:publish`."""
    rl_of = {"Accept": "application/octet-stream"}
    for path in (f"/catalog/{LENDING}", f"/catalog/{LENDING}@1", f"/catalog/{LENDING}@latest", f"/catalog/{LENDING}/graph"):
        for who in (world.runner, world.auditor, world.publisher):
            assert world.call("GET", path, who).status_code == 200, path
        for who in (world.others, world.nobody):
            forbidden(world.call("GET", path, who), repr(LENDING), "`aip:run:lending_loan_review`", "`aip:audit:lending_loan_review`", "`aip:publish`")
    fetched = world.call("GET", f"/catalog/{LENDING}", {**world.runner, **rl_of})
    assert fetched.status_code == 200 and fetched.content[:6] != b'{"erro' and len(fetched.content) > 1000, "the `.rl` itself"
    forbidden(world.call("GET", f"/catalog/{LENDING}", {**world.nobody, **rl_of}), "may not see")

    assert world.names("/catalog", world.runner) == [LENDING]
    refusal = world.call("GET", f"/catalog/{HR}", world.runner)
    message = forbidden(refusal, "ravi may not see the procedure 'hr_onboarding'", "`aip:run:hr_onboarding`", "such as `aip:run:hr_*`")
    assert refusal.json()["error"] == {"kind": "forbidden", "message": message, "procedure": HR,
                                       "needs": ["aip:run:hr_onboarding", "aip:audit:hr_onboarding", "aip:publish"]}
    forbidden(world.call("GET", f"/catalog/{HR}/graph", world.runner), repr(HR))
    forbidden(world.call("GET", "/catalog/no_such_thing", world.runner), "'no_such_thing'")
    missing = world.call("GET", "/catalog/no_such_thing", world.publisher)
    assert missing.status_code == 404 and missing.json()["error"]["kind"] == "not_found", "who may see every procedure is told there is none"
    missing = world.call("GET", "/catalog/lending_other", world.runner)
    assert missing.status_code == 404, "and so is a runner, within the names their role covers"


def test_a_bundle_by_id_follows_the_name_of_its_procedure(world):
    """`GET /bundles/{bundle_id}`, its `.rl`, its graph: the same, on the name of that bundle's procedure."""
    draft_id, draft = named(HR, world.tmp, " late")
    assert world.call("POST", "/bundles", world.others, content=draft).json()["draft"] is True
    rl_of = {"Accept": "application/octet-stream"}
    for bundle_id, name, may, may_not in ((world.ids[LENDING], LENDING, (world.runner, world.auditor, world.publisher), (world.others, world.nobody)),
                                          (draft_id, HR, (world.others, world.publisher), (world.runner, world.auditor, world.nobody))):
        for path in (f"/bundles/{bundle_id}", f"/bundles/{bundle_id}/graph"):
            for who in may:
                assert world.call("GET", path, who).status_code == 200, (path, name)
            for who in may_not:
                forbidden(world.call("GET", path, who), "may not see", repr(name))
        assert world.call("GET", f"/bundles/{bundle_id}", {**may[0], **rl_of}).status_code == 200
        forbidden(world.call("GET", f"/bundles/{bundle_id}", {**may_not[0], **rl_of}), repr(name))
    for who in (world.runner, world.nobody):
        assert world.call("GET", "/bundles/" + "0" * 64, who).status_code == 404, "a bundle the store does not hold is not found, for anyone"


def test_publishing_needs_the_publish_role(world):
    """`POST /catalog`, `POST /catalog/{name}/pin`, `/retire`: `aip:publish`."""
    _, second = named(LENDING, world.tmp, " second")
    everything_else = world.as_("eve", "aip:run:*", "aip:audit:*")
    calls = (("/catalog", {"content": second}), (f"/catalog/{LENDING}/pin", {"json": {"revision": "1"}}),
             (f"/catalog/{LENDING}/retire", {"json": {"revision": "1"}}))
    for path, how in calls:
        for who, user in ((everything_else, "eve"), (world.runner, "ravi"), (world.nobody, "nora")):
            refusal = world.call("POST", path, who, **how)
            assert forbidden(refusal) == f"{user} may not publish, pin or retire a procedure: that needs the role `aip:publish`"
            assert refusal.json()["error"]["needs"] == ["aip:publish"]
    entry = world.call("GET", f"/catalog/{LENDING}", world.runner).json()
    assert (entry["revision"], entry["retired"]) == ("1", False), "nothing was published, pinned or retired"
    for path, how in calls:
        assert world.call("POST", path, world.publisher, **how).status_code == 200, path
    assert world.call("GET", f"/catalog/{LENDING}", world.runner).json()["revision"] == "2", "revision 1 is retired"


def test_a_draft_needs_the_run_role_on_its_name(world):
    """`POST /bundles`: run on the name of the uploaded bundle's procedure."""
    draft_id, draft = named(LENDING, world.tmp, " draft")
    for who, user in ((world.auditor, "ada"), (world.publisher, "pat"), (world.others, "otto"), (world.nobody, "nora")):
        forbidden(world.call("POST", "/bundles", who, content=draft),
                  f"{user} may not upload a draft of the procedure 'lending_loan_review'", "`aip:run:lending_loan_review`")
    assert world.call("GET", f"/bundles/{draft_id}", world.publisher).status_code == 404, "a refused upload is not held"
    assert world.call("POST", "/bundles", world.runner, content=draft).json() == \
        {"bundle_id": draft_id, "name": LENDING, "existed": False, "draft": True}
    _, copy = named("assist", world.tmp)
    forbidden(world.call("POST", "/bundles", world.nobody, content=copy), "upload a draft of the procedure 'assist'", "`aip:run:assist`")
    assert world.call("POST", "/bundles", world.as_("zoe", "aip:run:assist"), content=copy).status_code == 200, \
        "a built-in is run as published; an edited copy of one needs the role like any draft"
    not_a_bundle = world.call("POST", "/bundles", world.nobody, content=b"not a bundle")
    assert not_a_bundle.status_code == 422, "an upload that is no bundle has no name to refuse on"


def test_recording_a_run_needs_the_run_role_on_the_bundles_name(world):
    """`POST /runs`: run on the name of the bundle's procedure."""
    lending, hr = world.ids[LENDING], world.ids[HR]
    reply = world.call("POST", "/runs", world.runner, json=posted(lending, "run-ravi", LENDING))
    assert reply.status_code == 200 and reply.json() == {"run_id": "run-ravi", "user": "ravi", "user_id": "id-ravi", "draft": False, "revision": "1"}
    for who, user in ((world.auditor, "ada"), (world.publisher, "pat"), (world.others, "otto"), (world.nobody, "nora")):
        refusal = world.call("POST", "/runs", who, json=posted(lending, f"run-{user}", LENDING))
        assert forbidden(refusal) == (f"{user} may not record a run of the procedure 'lending_loan_review': that needs the role "
                                      "`aip:run:lending_loan_review` (or one whose pattern covers that name, such as `aip:run:lending_*`)")
        assert refusal.json()["error"]["needs"] == ["aip:run:lending_loan_review"] and refusal.json()["error"]["procedure"] == LENDING
    assert world.runs(world.as_("zoe", "aip:audit:*")) == {"run-lending-rita", "run-hr-rita", "run-ravi"}, "a refused run is not kept"

    forbidden(world.call("POST", "/runs", world.runner, json=posted(hr, "run-sly", LENDING)), repr(HR), "`aip:run:hr_onboarding`")
    claimed = world.call("POST", "/runs", world.runner, json=posted(lending, "run-sly", HR))
    assert claimed.status_code == 200, "the role is matched against the bundle's name, not the one the client wrote"
    assert world.call("GET", "/runs/run-sly", world.runner).json()["name"] == LENDING, "and the run is recorded under the bundle's name"
    assert "run-sly" in world.runs(world.auditor) and "run-sly" not in world.runs(world.others)

    unknown = world.call("POST", "/runs", world.nobody, json=posted("f" * 64, "run-none", LENDING))
    assert unknown.status_code == 404 and unknown.json()["error"]["kind"] == "unknown_bundle"
    invalid = world.call("POST", "/runs", world.nobody, json={"run_id": "run-none"})
    assert invalid.status_code == 422 and invalid.json()["error"]["kind"] == "invalid_request"


def test_a_runner_sees_only_their_own_runs(world):
    """`GET /runs`: the caller's own runs, plus every run of the names the caller may audit."""
    lending, hr = world.ids[LENDING], world.ids[HR]
    ravi2 = world.as_("ravi", "aip:run:*")                                           # the same person, later, with a wider role
    assert world.call("POST", "/runs", world.runner, json=posted(lending, "run-ravi", LENDING)).status_code == 200
    assert world.call("POST", "/runs", ravi2, json=posted(hr, "run-ravi-hr", HR)).status_code == 200
    assert world.call("POST", "/runs", world.as_("lee", "aip:run:lending_*"), json=posted(lending, "run-lee", LENDING)).status_code == 200

    assert world.runs(world.runner) == {"run-ravi", "run-ravi-hr"}, "their own, whatever their roles are now, and nobody else's"
    assert world.runs(world.as_("lee", "aip:run:lending_*")) == {"run-lee"}
    assert world.runs(world.as_("rita")) == {"run-lending-rita", "run-hr-rita"}, "own runs need no role to read"
    assert world.runs(world.nobody) == set() and world.runs(world.publisher) == set(), "a publisher does not see runs"
    assert world.runs(world.runner, user="rita") == set() and world.runs(world.runner, name=HR) == {"run-ravi-hr"}, \
        "a filter narrows what the caller may see and never widens it"
    renamed = world.provider.headers("ravindra", ["aip:run:lending_*"], sub="id-ravi")
    assert world.runs(renamed) == {"run-ravi", "run-ravi-hr"}, "own is by the id that never changes, not the name"
    impostor = world.provider.headers("ravi", ["aip:run:lending_*"], sub="id-someone-else")
    assert world.runs(impostor) == set()


def test_an_auditor_reads_every_run_of_a_procedure_and_records_none(world):
    """`GET /runs` and `GET /runs/{run_id}` for the audit role, which `POST /runs` refuses."""
    lending = world.ids[LENDING]
    assert world.call("POST", "/runs", world.runner, json=posted(lending, "run-ravi", LENDING)).status_code == 200
    assert world.runs(world.auditor) == {"run-lending-rita", "run-ravi"}, "every run of the lending procedure, whoever ran it"
    assert world.runs(world.auditor, name=HR) == set() and world.runs(world.auditor, user="ravi") == {"run-ravi"}
    for run_id in ("run-lending-rita", "run-ravi"):
        read = world.call("GET", f"/runs/{run_id}", world.auditor)
        assert read.status_code == 200 and read.json()["name"] == LENDING
    forbidden(world.call("POST", "/runs", world.auditor, json=posted(lending, "run-ada", LENDING)), "ada may not record a run", "`aip:run:lending_loan_review`")
    assert world.runs(world.as_("ada", "aip:audit:lending_*", "aip:run:lending_*")) == {"run-lending-rita", "run-ravi"}
    assert world.runs(world.as_("zoe", "aip:audit:*")) == {"run-lending-rita", "run-hr-rita", "run-ravi"}


def test_one_run_is_read_by_who_ran_it_or_an_auditor_of_its_procedure(world):
    """`GET /runs/{run_id}`: the caller's own run, or audit on its procedure's name."""
    assert world.call("POST", "/runs", world.runner, json=posted(world.ids[LENDING], "run-ravi", LENDING)).status_code == 200
    assert world.call("GET", "/runs/run-ravi", world.runner).json()["identity"]["user_id"] == "id-ravi"
    assert world.call("GET", "/runs/run-ravi", world.auditor).status_code == 200
    for who, user in ((world.as_("lee", "aip:run:lending_*"), "lee"), (world.publisher, "pat"), (world.others, "otto"), (world.nobody, "nora")):
        refusal = world.call("GET", "/runs/run-ravi", who)
        assert forbidden(refusal) == (f"{user} may not read other users' runs of the procedure 'lending_loan_review': that needs the role "
                                      "`aip:audit:lending_loan_review` (or one whose pattern covers that name, such as `aip:audit:lending_*`)")
        assert refusal.json()["error"]["needs"] == ["aip:audit:lending_loan_review"]
    forbidden(world.call("GET", "/runs/run-hr-rita", world.auditor), repr(HR), "`aip:audit:hr_onboarding`")
    assert world.call("GET", "/runs/run-hr-rita", world.others).status_code == 200
    for who in (world.auditor, world.nobody):
        assert world.call("GET", "/runs/run-nowhere", who).status_code == 404


def test_the_audit_queries_and_the_export_need_an_audit_role(world):
    """`GET /audit`, `/audit/{query}`, `/export/runs` with nothing named: an `aip:audit:` role (what each
    answers about is in `test_queries.py`)."""
    for path in ("/audit", "/audit/model-answers", "/export/runs"):
        for who, user in ((world.runner, "ravi"), (world.publisher, "pat"), (world.nobody, "nora")):
            forbidden(world.call("GET", path, who), f"{user} may not ask the audit queries or export runs", "`aip:audit:` role")
        assert world.call("GET", path, world.auditor).status_code == 200, path
        refused(world.served.request("GET", path), "missing_token")


def test_a_caller_with_no_role_lists_the_built_ins_and_runs_assist(backend, provider, tmp_path):
    world = World(backend, provider, tmp_path, builtins=True)
    for path, params in (("/catalog", {}), ("/bundles", {}), ("/catalog/search", {"q": "procedure billing message", "limit": 100})):
        assert world.names(path, world.nobody, **params) == SHIPPED, f"{path}: exactly the four built-ins"
        assert world.names(path, world.runner, **params) == sorted([*SHIPPED, LENDING]), f"{path}: always the built-ins"
    described = world.call("GET", "/catalog/assist", world.nobody)
    assert described.status_code == 200 and world.call("GET", "/catalog/assist/graph", world.nobody).status_code == 200
    assist = described.json()["bundle_id"]
    assert world.call("GET", f"/bundles/{assist}", {**world.nobody, "Accept": "application/octet-stream"}).status_code == 200
    reply = world.call("POST", "/runs", world.nobody, json=posted(assist, "run-nora", "assist"))
    assert reply.status_code == 200 and reply.json() == {"run_id": "run-nora", "user": "nora", "user_id": "id-nora", "draft": False, "revision": "1"}
    assert world.runs(world.nobody) == {"run-nora"} and world.call("GET", "/runs/run-nora", world.nobody).json()["name"] == "assist"
    assert world.runs(world.runner) == set() and "run-nora" in world.runs(world.as_("zoe", "aip:audit:assist"))
    forbidden(world.call("POST", "/catalog/assist/retire", world.nobody, json={"revision": "1"}), "`aip:publish`")

    client = aip.Client(Server("http://testserver", token=provider.sign("nora"), session=world.served), agent="tests")
    assert [e.name for e in client.list()] == SHIPPED
    paused = client.run("assist", {"task": "what can I run here?", "outcome": "a list"}, workdir=tmp_path)
    assert isinstance(paused, aip.Paused) and paused.recorded is True, "`aip agent` works for anyone signed in"
    assert world.served.runs[paused.run_id]["identity"] == {"agent": "tests", "session": None, "user": "nora", "user_id": "id-nora"}


def test_an_open_server_and_one_with_tokens_ask_for_no_role(backend, tmp_path):
    """The same calls with no pass at all: nothing here is refused for a role."""
    lending, data = named(LENDING, tmp_path)
    for served, headers in ((Served(backend), {}), (Served(backend, token_names={"secret": "zach"}), {"Authorization": "Bearer secret"})):
        assert served.request("POST", "/catalog", content=data, headers=headers).status_code == 200
        assert served.request("POST", "/runs", json=posted(lending, "run-0001", "whatever_the_client_wrote"), headers=headers).status_code == 200
        assert served.request("GET", "/runs/run-0001", headers=headers).json()["name"] == "whatever_the_client_wrote", "as in 0.9"
        for path in ("/catalog", "/bundles", "/runs", f"/catalog/{LENDING}", f"/bundles/{lending}", "/audit", "/audit/model-answers"):
            assert served.request("GET", path, headers=headers).status_code == 200, path


# --------------------------------------------------------- the client, when refused


def test_a_refused_recording_does_not_stop_the_run(world, tmp_path, monkeypatch, capsys):
    """The run happens on the caller's machine, so it finishes; the stop is reported as not
    recorded, in the server's words, the way a server that is down is."""
    session = Server("http://testserver", token=world.provider.sign("ravi", ["aip:run:lending_*"]), session=world.served)
    client = aip.Client(session, agent="tests")
    sentence = ("forbidden: ravi may not upload a draft of the procedure 'hr_onboarding': that needs the role `aip:run:hr_onboarding` "
                "(or one whose pattern covers that name, such as `aip:run:hr_*`)")
    paused = client.run(folder_of(HR, tmp_path), {"message": "I was charged twice."}, workdir=tmp_path)
    assert isinstance(paused, aip.Paused) and paused.recorded is False and client.recording_error == sentence
    done = client.resume(paused, {"billing": True, "tone": "angry"})
    assert isinstance(done, aip.Done) and done.recorded is False, "the run still finishes"
    assert world.runs(world.as_("zoe", "aip:audit:*")) == {"run-lending-rita", "run-hr-rita"}, "and the server has none of it"

    recorded = client.run(folder_of(LENDING, tmp_path), {"message": "I was charged twice."}, workdir=tmp_path)
    assert recorded.recorded is True and client.recording_error is None
    auditor = aip.Client(Server("http://testserver", token=world.provider.sign("ada", ["aip:audit:lending_*"]), session=world.served), agent="tests")
    fetched = auditor.run(LENDING, {"message": "I was charged twice."}, workdir=tmp_path)
    assert isinstance(fetched, aip.Paused) and fetched.recorded is False, "an auditor may fetch a procedure, and a run of it is not recorded"
    assert auditor.recording_error.startswith("forbidden: ada may not record a run of the procedure 'lending_loan_review'")

    from aip.client import cli

    monkeypatch.setattr(cli, "_server", lambda: session)
    assert cli.main(["run", str(folder_of(HR, tmp_path)), "--inputs", '{"message": "I was charged twice."}', "--workdir", str(tmp_path)]) == 0
    said = capsys.readouterr()
    assert '"recorded": false' in said.out and f"aip: not recorded: {sentence}; the next stop will try again" in said.err


def test_any_other_refusal_is_printed_as_the_server_wrote_it(world, tmp_path, monkeypatch, capsys):
    session = Server("http://testserver", token=world.provider.sign("ravi", ["aip:run:lending_*"]), session=world.served)
    client = aip.Client(session, agent="tests")
    assert [e.name for e in client.list()] == [LENDING] and client.describe(LENDING).name == LENDING
    sentence = ("ravi may not see the procedure 'hr_onboarding': that needs the role `aip:run:hr_onboarding` or `aip:audit:hr_onboarding` "
                "(or one whose pattern covers that name, such as `aip:run:hr_*`), or `aip:publish`")
    for call in (lambda: client.describe(HR), lambda: client.pull(HR), lambda: client.run(HR, {}, workdir=tmp_path)):
        with pytest.raises(ServerError) as refusal:
            call()
        assert (refusal.value.status, refusal.value.kind, refusal.value.message) == (403, "forbidden", sentence)
        assert refusal.value.extra == {"procedure": HR, "needs": ["aip:run:hr_onboarding", "aip:audit:hr_onboarding", "aip:publish"]}
    with pytest.raises(ServerError) as refusal:
        client.publish(folder_of(LENDING, tmp_path))
    assert refusal.value.message == "ravi may not publish, pin or retire a procedure: that needs the role `aip:publish`"

    from aip.client import cli

    monkeypatch.setattr(cli, "_server", lambda: session)
    for argv, words in ((["info", HR], f"aip: forbidden: {sentence}\n"),
                        (["publish", str(folder_of(LENDING, tmp_path))], "aip: forbidden: ravi may not publish, pin or retire a procedure: that needs the role `aip:publish`\n"),
                        (["audit", "model-answers"], "aip: forbidden: ravi may not ask the audit queries or export runs: that needs an `aip:audit:` role, such as `aip:audit:*`\n")):
        assert cli.main(argv) == 1
        assert capsys.readouterr().err == words

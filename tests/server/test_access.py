"""A server told to use an identity provider (`[access]`, `aip.server.access`), over each backend,
with the stand-in provider of `tests/provider.py`: who a pass says is calling, which passes are
refused and with what kind, keys rotated at the provider, and the config that turns it on.

Every signed-in caller may do everything here; what a role allows is checked where roles decide."""

from __future__ import annotations

from pathlib import Path

import pytest

from aip.compiler import compile_folder, example_dir, write_bundle
from aip.server import audit
from aip.server.access import CHOOSE_ONE, SIGN_IN, Access, AccessError, Caller, Verifier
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
    zach = provider.headers("zach", sub="8f1c-zach")
    bundle_id, data = rl(tmp_path)
    assert served.request("POST", "/catalog", content=data, headers=zach).status_code == 200, "every signed-in caller may publish, for now"
    assert [e["name"] for e in served.request("GET", "/catalog", headers=zach).json()] == ["billing_support"]

    claimed = run_of(bundle_id, user="mallory", user_id="someone-else")
    reply = served.request("POST", "/runs", json=claimed, headers=zach)
    assert reply.status_code == 200, reply.text
    assert reply.json() == {"run_id": "run-0001", "user": "zach", "user_id": "8f1c-zach", "draft": False, "revision": "1"}
    stored = served.request("GET", "/runs/run-0001", headers=zach).json()
    assert stored["identity"] == {"agent": "claude", "session": "s1", "user": "zach", "user_id": "8f1c-zach"}, \
        "the user and the id are the pass's, whatever the client claimed"

    ana = provider.headers("ana")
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
        assert set(other.request("GET", "/health").json()) == {"aip", "language", "backend", "local"}, "an open server and one with tokens say nothing"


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

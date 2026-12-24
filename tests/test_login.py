"""The client signs in (`aip.client.login`): `aip login` and `aip logout`, the pass renewed before
a call, the service account of `AIP_CLIENT_ID` and `AIP_CLIENT_SECRET`, and what `aip config`
shows. The identity provider is the stand-in of `tests/provider.py`, answering over HTTP on a
loopback port as a real one would; the server is the real one in process, told to use it. The
`aip` command is pointed at that server through the seam the other suites use (`cli._server`),
with the server the config names, so what is sent is what the config holds.
"""

from __future__ import annotations

import io
import json
import threading
import time
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import pytest
from aip.compiler import example_dir, relate

import aip
from aip.client import config
from aip.client.cli import main
from aip.client.login import SIGNED_OUT, SignedOut, SignIn, claims
from aip.client.server import Server, ServerError, configured
from provider import Provider
from served import Served, serve

pytestmark = pytest.mark.skipif(not relate.available(), reason=relate.INSTALL_HINT)

URL = "http://aip.test"
AGENT = example_dir("billing-support-agent")        # pauses at its first step with no model
CALM = "I was charged twice for March. Could you check?"
EVERYTHING = ["aip:publish", "aip:run:*", "aip:audit:*"]


@pytest.fixture
def provider():
    provider = Provider()
    provider.serve()
    provider.users = {"zach": list(EVERYTHING), "ana": ["aip:run:lending_*"]}
    provider.add_client("robot", "its-secret", ["aip:publish", "aip:run:*"])
    provider.auto_approve = "zach"
    yield provider
    provider.close()


@pytest.fixture
def served(provider):
    """A server that uses the provider, and the config pointing at it."""
    served = Served(access=provider.verifier())
    config.configure(server=URL)
    with mock.patch("aip.client.cli._server", side_effect=lambda: configured(session=served)):
        yield served
    served.close()


def aip_(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


def kept() -> dict:
    return config.load_config()["sign_in"][URL]


# ---------------------------------------------------------------------------- signing in


def test_login_then_list_works(served, provider):
    code, out, err = aip_("list")
    assert code == 1 and err == "aip: missing_token: this server uses an identity provider; run `aip login`\n"

    code, out, err = aip_("login")
    assert (code, err) == (0, ""), err
    assert f"to sign in to {URL}, open {provider.issuer}/activate in any browser and enter the code " in out
    assert out.endswith(f"signed in to {URL} as zach\n")
    assert provider.grants == ["urn:ietf:params:oauth:grant-type:device_code"]

    assert aip_("list") == (0, "nothing published\n", "")
    assert aip_("publish", str(AGENT))[0] == 0
    code, out, _ = aip_("list")
    assert code == 0 and "billing_support_agent" in out
    assert provider.grants == ["urn:ietf:params:oauth:grant-type:device_code"], "a pass that is not running out is not renewed"


def test_the_two_commands_are_the_sdks_calls(served, provider):
    for command, method in ((["login"], "login"), (["login", "--pass"], "current_pass"), (["logout"], "logout")):
        with mock.patch.object(aip.Client, method, autospec=True, side_effect=getattr(aip.Client, method)) as spy:
            assert aip_(*command)[0] == 0 and spy.called, f"`aip {' '.join(command)}` does not call Client.{method}"


def test_login_waits_for_the_person_to_enter_the_code(served, provider):
    provider.auto_approve = None
    asked: list[float] = []
    result: list = []
    thread = threading.Thread(target=lambda: result.append(aip.Client(configured(session=served)).login(lambda line: None)))
    with mock.patch("aip.client.login._wait", side_effect=lambda seconds: (asked.append(seconds), time.sleep(0.01))):
        thread.start()
        deadline = time.monotonic() + 10
        while not asked and time.monotonic() < deadline:        # the client has asked once and been told to wait
            time.sleep(0.01)
        assert asked and config.sign_in(URL) is None and len(provider.pending()) == 1
        provider.approve("ana")
        thread.join(10)
    assert result and result[0]["user"] == "ana" and result[0]["server"] == URL and result[0]["issuer"] == provider.issuer
    assert "pass" not in result[0] and "renewal" not in result[0]
    assert provider.grants.count("urn:ietf:params:oauth:grant-type:device_code") >= 2
    assert kept()["user"] == "ana" and claims(kept()["pass"])["roles"] == ["aip:run:lending_*"]


def test_a_refused_sign_in_and_an_application_the_provider_does_not_know(served, provider):
    provider.auto_approve = None
    with mock.patch("aip.client.login._wait", side_effect=lambda seconds: provider.deny()):
        code, out, err = aip_("login")
    assert code == 1 and err == "aip: not signed in: the sign-in was refused; run `aip login` to try again\n"
    assert config.sign_in(URL) is None

    provider.audience = "another-application"          # the provider no longer knows the application the server names
    code, out, err = aip_("login")
    assert code == 1 and "did not start a sign-in for the application 'aip'" in err


@pytest.mark.parametrize("state", ["open", "tokens"])
def test_login_on_an_open_or_token_server_says_there_is_nothing_to_sign_in_to(state):
    served = serve(state)
    config.configure(server=URL, token=served.token or "")
    with mock.patch("aip.client.cli._server", side_effect=lambda: configured(session=served)):
        assert aip_("login") == (0, f"nothing to sign in to: {URL} does not use an identity provider\n", "")
        assert aip_("logout") == (0, f"nobody was signed in to {URL}\n", "")
        assert aip_("login", "--pass") == (1, "", "aip: not signed in: run `aip login`\n")
        assert aip_("list") == (0, "nothing published\n", "")
    assert "sign_in" not in config.load_config()
    code, out, _ = aip_("config")
    assert code == 0 and "signed in" not in out
    served.close()


def test_login_with_no_server_configured():
    code, out, err = aip_("login")
    assert code == 1 and err.startswith("aip: no server is configured")


# ---------------------------------------------------------------------------- renewing


def test_a_pass_past_its_expiry_is_renewed_without_the_person_noticing(served, provider):
    provider.lifetime = -120                            # the pass `aip login` gets has already run out
    assert aip_("login")[0] == 0
    first = kept()
    assert first["expires"] < time.time()
    provider.lifetime = 300

    assert aip_("list") == (0, "nothing published\n", "")
    renewed = kept()
    assert provider.grants[-1] == "refresh_token" and provider.grants.count("refresh_token") == 1
    assert renewed["pass"] != first["pass"] and renewed["renewal"] != first["renewal"] and renewed["expires"] > time.time() + 200
    assert renewed["user"] == "zach"

    assert aip_("list")[0] == 0 and provider.grants.count("refresh_token") == 1, "the renewed pass is the one sent from then on"


def test_a_pass_about_to_run_out_is_renewed_before_the_call(served, provider):
    provider.lifetime = 10                              # good for ten more seconds: inside the client's margin
    assert aip_("login")[0] == 0
    provider.lifetime = 300
    assert aip_("list")[0] == 0 and provider.grants[-1] == "refresh_token"


def test_a_pass_the_server_says_ran_out_is_renewed_and_the_call_sent_again(served, provider):
    """The client's clock is behind: it thinks the pass is good, and the server refuses it."""
    provider.lifetime = -120
    assert aip_("login")[0] == 0
    config.save_sign_in(URL, {**kept(), "expires": time.time() + 3600})
    provider.lifetime = 300
    served.requests.clear()
    assert aip_("list") == (0, "nothing published\n", "")
    assert served.requests == [("GET", "/catalog"), ("GET", "/catalog")] and provider.grants[-1] == "refresh_token"


def test_a_revoked_renewal_token_gives_the_signed_out_sentence(served, provider):
    provider.lifetime = -120
    assert aip_("login")[0] == 0
    provider.lifetime = 300
    provider.revoke("zach")

    assert SIGNED_OUT == "signed out: run `aip login`"
    assert aip_("list") == (1, "", "aip: signed out: run `aip login`\n")
    assert config.sign_in(URL) is None, "a sign-in that cannot be renewed is forgotten"
    code, out, _ = aip_("config")
    assert "signed in" not in out
    assert aip_("list") == (1, "", "aip: missing_token: this server uses an identity provider; run `aip login`\n")

    with pytest.raises(SignedOut) as refused:               # the SDK raises it as a `ServerError`
        config.save_sign_in(URL, {"pass": "x.y.z", "renewal": "gone", "token_endpoint": provider.issuer + "/token", "expires": 0})
        aip.Client(session=served).list()
    assert isinstance(refused.value, ServerError) and (refused.value.kind, str(refused.value)) == ("signed_out", SIGNED_OUT)

    assert aip_("login")[0] == 0 and aip_("list")[0] == 0   # and signing in again is all it takes


def test_a_run_goes_on_unrecorded_when_the_sign_in_is_gone(served, provider, tmp_path):
    provider.lifetime = -120
    assert aip_("login")[0] == 0
    provider.revoke()
    code, out, err = aip_("run", str(AGENT), "--inputs", json.dumps({"message": CALM}), "--workdir", str(tmp_path))
    paused = json.loads(out)
    assert code == 0 and paused["paused"] == "task" and paused["recorded"] is False
    assert err == "aip: not recorded: signed out: run `aip login`; the next stop will try again\n"


def test_a_provider_that_does_not_answer_does_not_sign_anyone_out(served, provider):
    provider.lifetime = 10
    assert aip_("login")[0] == 0
    stopped = kept()
    provider.close()
    assert aip_("list")[0] == 0, "the pass has not run out yet, so it is still sent"
    config.save_sign_in(URL, {**stopped, "expires": time.time() - 1})
    code, _, err = aip_("list")
    assert code == 1 and err.startswith("aip: the sign-in could not be renewed, the identity provider did not answer")
    assert config.sign_in(URL) == {**stopped, "expires": kept()["expires"]}, "the sign-in is kept for when it answers again"


# ---------------------------------------------------------------------------- signing out, and what is shown


def test_logout_forgets_the_pass_and_the_renewal_token(served, provider):
    assert aip_("login")[0] == 0
    assert set(kept()) == {"issuer", "client_id", "token_endpoint", "user", "pass", "renewal", "expires"}
    assert aip_("logout") == (0, f"signed out of {URL}\n", "")
    text = config.config_path().read_text()
    assert "sign_in" not in text and "pass" not in text and "renewal" not in text
    assert config.load_config() == {"server": URL}
    assert aip_("list")[0] == 1
    assert aip_("logout") == (0, f"nobody was signed in to {URL}\n", "")


def test_config_shows_who_is_signed_in_and_never_the_pass(served, provider):
    code, before, _ = aip_("config")
    assert code == 0 and "signed in" not in before
    assert aip_("login")[0] == 0
    code, out, _ = aip_("config")
    saved = kept()
    assert code == 0 and "signed in: zach  (`aip logout` signs out)\n" in out
    assert saved["pass"] not in out and saved["renewal"] not in out
    told, untold = "store:  relate, in memory\n", [line + "\n" for line in before.splitlines() if line.startswith("store:  unknown: ")]
    assert told in out and len(untold) == 1, "the server says where its store is to someone signed in, and not before"
    assert out.replace("signed in: zach  (`aip logout` signs out)\n", "").replace(told, untold[0]) == before
    s = aip.settings()
    assert (s.signed_in, s.user, s.service_account) == (True, "zach", None)
    assert saved["pass"] not in repr(s) and saved["renewal"] not in repr(s)
    assert config.config_path().stat().st_mode & 0o777 == 0o600


def test_login_pass_prints_the_current_pass_renewed(served, provider):
    assert aip_("login", "--pass") == (1, "", "aip: not signed in: run `aip login`\n")
    provider.lifetime = -120
    assert aip_("login")[0] == 0
    provider.lifetime = 300
    code, out, err = aip_("login", "--pass")
    assert (code, err) == (0, "") and out == kept()["pass"] + "\n" and provider.grants[-1] == "refresh_token"
    assert aip.Client(session=served).current_pass() == kept()["pass"]
    assert served.http.get("/catalog", headers={"Authorization": f"Bearer {out.strip()}"}).status_code == 200


def test_a_pass_goes_only_to_the_server_it_was_issued_for(served, provider):
    assert aip_("login")[0] == 0
    saved = kept()
    sent: list = []

    class Elsewhere:
        def request(self, method, path, headers=None, **kwargs):
            sent.append(headers)
            return served.http.request(method, path, headers=headers, **kwargs)

    config.configure(server="http://elsewhere.test")
    with mock.patch("aip.client.cli._server", side_effect=lambda: configured(session=Elsewhere())):
        assert aip_("list")[0] == 1
        code, out, _ = aip_("config")
    assert sent == [{}, {}] and "signed in" not in out, "nothing is sent to a server at another address: not by `list`, not by `config`"
    config.configure(server=URL)
    assert kept() == saved and aip_("list")[0] == 0, "and pointing back uses the sign-in again"


def test_a_token_given_to_the_client_outright_is_what_it_sends(served, provider):
    """`Client(token=...)` says what to send; the kept sign-in is for a client that was told nothing."""
    assert aip_("login")[0] == 0
    ana = provider.sign("ana", ["aip:run:*"])
    client = aip.Client(token=ana, session=served, agent="tests")
    assert client.server.bearer() == ana
    assert aip.Client(session=served).server.bearer() == kept()["pass"]
    assert Server(URL, session=served).bearer() is None, "a bare `Server` sends what it is given"


# ---------------------------------------------------------------------------- an agent with no person


def test_the_two_variables_alone_record_a_run_under_the_service_accounts_name(served, provider, tmp_path, monkeypatch):
    monkeypatch.setenv("AIP_CLIENT_ID", "robot")
    monkeypatch.setenv("AIP_CLIENT_SECRET", "its-secret")
    assert aip_("publish", str(AGENT))[0] == 0
    code, out, err = aip_("run", "billing_support_agent", "--inputs", json.dumps({"message": CALM}), "--workdir", str(tmp_path))
    paused = json.loads(out)
    assert (code, err) == (0, "") and paused["recorded"] is True
    record = served.runs[paused["run_id"]]
    assert record["identity"]["user"] == "service-account-robot" and record["identity"]["user_id"] == "id-robot"
    assert record["identity"]["agent"] == "cli"
    assert set(provider.grants) == {"client_credentials"}
    assert "sign_in" not in config.load_config(), "a service account's pass is not written anywhere"
    code, out, _ = aip_("config")
    assert "signed in: as the service account robot (AIP_CLIENT_ID, AIP_CLIENT_SECRET)" in out and "its-secret" not in out


def test_the_service_accounts_pass_is_fetched_once_and_again_when_it_runs_out(served, provider, monkeypatch):
    monkeypatch.setenv("AIP_CLIENT_ID", "robot")
    monkeypatch.setenv("AIP_CLIENT_SECRET", "its-secret")
    client = aip.Client(session=served, agent="tests")
    client.list(), client.list(), client.search("refund")
    assert provider.grants == ["client_credentials"] and served.requests.count(("GET", "/health")) == 1
    provider.lifetime = 10                              # the next one is inside the margin: every call fetches another
    client.server.sign_in = SignIn(URL)
    client.list(), client.list()
    assert provider.grants == ["client_credentials"] * 3


def test_the_service_account_comes_before_a_kept_sign_in_and_a_wrong_secret_is_said(served, provider, monkeypatch):
    assert aip_("login")[0] == 0
    monkeypatch.setenv("AIP_CLIENT_ID", "robot")
    monkeypatch.setenv("AIP_CLIENT_SECRET", "its-secret")
    assert claims(aip.Client(session=served).current_pass())["preferred_username"] == "service-account-robot"
    monkeypatch.setenv("AIP_CLIENT_SECRET", "wrong")
    code, _, err = aip_("list")
    assert code == 1 and err.startswith(f"aip: the identity provider at {provider.issuer} refused the service account 'robot' "
                                        "(AIP_CLIENT_ID, AIP_CLIENT_SECRET)")
    monkeypatch.delenv("AIP_CLIENT_ID")                  # one of the two is not a service account
    assert aip_("list")[0] == 0


@pytest.mark.parametrize("state", ["open", "tokens"])
def test_the_two_variables_change_nothing_on_an_open_or_token_server(state, monkeypatch, tmp_path):
    monkeypatch.setenv("AIP_CLIENT_ID", "robot")
    monkeypatch.setenv("AIP_CLIENT_SECRET", "its-secret")
    served = serve(state)
    config.configure(server=URL, token=served.token or "")
    client = aip.Client(session=served, agent="tests")
    client.publish(AGENT)
    paused = client.run("billing_support_agent", {"message": CALM}, workdir=tmp_path)
    assert paused.recorded is True and served.runs[paused.run_id]["identity"]["user"] == served.user
    served.close()


# ---------------------------------------------------------------------------- the SDK and `aip mcp`


def test_the_sdk_and_aip_mcp_act_under_the_persons_sign_in(served, provider, tmp_path):
    """An agent on a person's machine: its runs carry the person as `user` and the agent as `agent`."""
    import anyio
    from mcp import Client as McpClient
    from mcp import Implementation

    from aip.mcp import build, result_object

    assert aip_("login")[0] == 0
    client = aip.Client(session=served, agent="my-agent")
    assert client.publish(AGENT).name == "billing_support_agent"
    paused = client.run("billing_support_agent", {"message": CALM}, workdir=tmp_path)
    assert served.runs[paused.run_id]["identity"] == {"agent": "my-agent", "session": None, "user": "zach", "user_id": "id-zach"}

    async def through_mcp() -> dict:
        async with McpClient(build(aip.Client(session=served)), client_info=Implementation(name="claude-code", version="1")) as session:
            result = await session.call_tool("run", {"target": "billing_support_agent", "inputs": {"message": CALM},
                                                     "workdir": str(tmp_path)})
            assert not result.is_error, result.content
            return result_object(result)

    stopped = anyio.run(through_mcp)
    identity = served.runs[stopped["run_id"]]["identity"]
    assert stopped["recorded"] is True and (identity["user"], identity["agent"]) == ("zach", "claude-code")


# ---------------------------------------------------------------------------- the stand-in as a process


def test_the_stand_in_provider_runs_as_a_process():
    import subprocess
    import sys
    from pathlib import Path

    import httpx

    process = subprocess.Popen([sys.executable, str(Path(__file__).parent / "provider.py"), "--audience", "aip-test",
                                "--user", "zach=aip:run:lending_*,aip:publish", "--client", "robot:its-secret=aip:run:*",
                                "--approve", "zach", "--lifetime", "60"], stdout=subprocess.PIPE, text=True)
    try:
        said = process.stdout.readline().split()
        assert said[0] == "issuer" and said[1].startswith("http://127.0.0.1:")
        issuer = said[1]
        found = httpx.get(issuer + "/.well-known/openid-configuration").json()
        assert found["issuer"] == issuer and httpx.get(found["jwks_uri"]).json()["keys"]
        device = httpx.post(found["device_authorization_endpoint"], data={"client_id": "aip-test", "scope": "openid"}).json()
        reply = httpx.post(found["token_endpoint"], data={"grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                                                         "device_code": device["device_code"], "client_id": "aip-test"}).json()
        body = claims(reply["access_token"])
        assert (body["preferred_username"], body["roles"], body["aud"], body["iss"]) == \
            ("zach", ["aip:run:lending_*", "aip:publish"], "aip-test", issuer)
        assert 0 < body["exp"] - time.time() <= 60 and reply["refresh_token"]
        robot = httpx.post(found["token_endpoint"], data={"grant_type": "client_credentials", "client_id": "robot",
                                                         "client_secret": "its-secret"}).json()
        assert claims(robot["access_token"])["roles"] == ["aip:run:*"]
    finally:
        process.terminate()
        process.wait(10)

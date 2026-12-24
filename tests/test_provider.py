"""The stand-in identity provider's browser sign-in (`tests/provider.py`): the authorization-code
flow with PKCE that the console's hosted page uses (aip#55), over HTTP as a browser and a page
would call it. The stand-in is what the console's end-to-end suite signs in through, so what it
checks is checked here: the redirect address, the `state` handed back, the verifier, a code
used once, and that a page on another origin may read the documents and `/token` (CORS).
"""

from __future__ import annotations

import re
import secrets
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from aip.client.login import claims
from provider import Provider, challenge_of

PAGE = "http://localhost:5177/team/console/"          # the page's address: where the provider sends the browser back
ORIGIN = "http://localhost:5177"


@pytest.fixture
def provider():
    provider = Provider()
    provider.serve()
    provider.users = {"zach": ["aip:run:lending_*"], "ana": ["aip:audit:lending_*"]}
    provider.redirects = [PAGE]
    yield provider
    provider.close()


def asking(provider: Provider, verifier: str, **changed: str | None) -> dict[str, str]:
    """What a page sends `/authorize`; a value of None leaves one out."""
    query = {"response_type": "code", "client_id": provider.audience, "redirect_uri": PAGE, "state": "s-123",
             "scope": "openid profile email offline_access", "code_challenge": challenge_of(verifier),
             "code_challenge_method": "S256", **changed}
    return {name: value for name, value in query.items() if value is not None}


def answer(response: httpx.Response) -> dict[str, str]:
    """The query of the address a redirect sends the browser to, which must be the page's."""
    assert response.status_code == 302, response.text
    to = urlsplit(response.headers["location"])
    assert f"{to.scheme}://{to.netloc}{to.path}" == PAGE
    return {name: values[0] for name, values in parse_qs(to.query).items()}


def sign_in(provider: Provider, user: str = "zach", **form: str) -> tuple[dict[str, str], str]:
    """Through the sign-in page as `user`: what comes back to the page, and the verifier."""
    verifier = secrets.token_urlsafe(32)
    asked = asking(provider, verifier)
    page = httpx.get(provider.issuer + "/authorize", params=asked)
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    # The form carries what the page asked for, so the person's choice goes back with it.
    hidden = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)">', page.text))
    assert hidden["state"] == "s-123" and hidden["redirect_uri"] == PAGE
    return answer(httpx.post(provider.issuer + "/authorize", data={**hidden, **(form or {"user": user})})), verifier


def exchange(provider: Provider, code: str, verifier: str, **changed: str) -> httpx.Response:
    return httpx.post(provider.issuer + "/token", headers={"Origin": ORIGIN},
                      data={"grant_type": "authorization_code", "code": code, "redirect_uri": PAGE,
                            "client_id": provider.audience, "code_verifier": verifier, **changed})


def test_discovery_names_the_browser_sign_in_and_answers_a_page_on_another_origin(provider):
    found = httpx.get(provider.issuer + "/.well-known/openid-configuration", headers={"Origin": ORIGIN})
    assert found.headers["access-control-allow-origin"] == "*"
    document = found.json()
    assert document["authorization_endpoint"] == provider.issuer + "/authorize"
    assert document["end_session_endpoint"] == provider.issuer + "/logout"
    assert document["code_challenge_methods_supported"] == ["S256"]
    assert httpx.get(document["jwks_uri"], headers={"Origin": ORIGIN}).headers["access-control-allow-origin"] == "*"
    preflight = httpx.options(document["token_endpoint"], headers={"Origin": ORIGIN, "Access-Control-Request-Method": "POST",
                                                                   "Access-Control-Request-Headers": "content-type"})
    assert preflight.status_code == 204 and preflight.headers["access-control-allow-origin"] == "*"


def test_the_sign_in_page_offers_each_user_and_a_code_becomes_their_pass(provider):
    page = httpx.get(provider.issuer + "/authorize", params=asking(provider, "v" * 43))
    assert 'name="user" value="ana"' in page.text and 'name="user" value="zach"' in page.text and 'name="deny"' in page.text

    back, verifier = sign_in(provider, "ana")
    assert back["state"] == "s-123" and "error" not in back
    reply = exchange(provider, back["code"], verifier)
    assert reply.status_code == 200 and reply.headers["access-control-allow-origin"] == "*"
    issued = reply.json()
    body = claims(issued["access_token"])
    assert (body["preferred_username"], body["roles"], body["aud"]) == ("ana", ["aip:audit:lending_*"], provider.audience)
    assert issued["refresh_token"] and issued["expires_in"] == 300
    assert claims(issued["id_token"])["preferred_username"] == "ana"
    assert provider.grants == ["authorization_code"]

    # The renewal token it came with renews it, as the device flow's does.
    renewed = httpx.post(provider.issuer + "/token", data={"grant_type": "refresh_token", "refresh_token": issued["refresh_token"],
                                                           "client_id": provider.audience}).json()
    assert claims(renewed["access_token"])["preferred_username"] == "ana"


def test_a_name_typed_signs_in_and_one_the_provider_does_not_know_is_asked_again(provider):
    back, verifier = sign_in(provider, name="zach")
    assert claims(exchange(provider, back["code"], verifier).json()["access_token"])["preferred_username"] == "zach"

    asked = asking(provider, "v" * 43)
    again = httpx.post(provider.issuer + "/authorize", data={**asked, "name": "mallory"})
    assert again.status_code == 200 and "no user &#x27;mallory&#x27; here" in again.text and 'name="deny"' in again.text
    assert provider.codes == {}


def test_a_wrong_verifier_is_refused_and_a_code_is_used_once(provider):
    back, verifier = sign_in(provider)
    refused = exchange(provider, back["code"], "not-the-verifier")
    assert refused.status_code == 400 and refused.json()["error"] == "invalid_grant"
    assert "code_verifier" in refused.json()["error_description"]
    # The code went with the attempt: the right verifier comes too late.
    assert exchange(provider, back["code"], verifier).json()["error"] == "invalid_grant"

    back, verifier = sign_in(provider)
    assert exchange(provider, back["code"], verifier).status_code == 200
    assert exchange(provider, back["code"], verifier).json()["error"] == "invalid_grant"

    back, verifier = sign_in(provider)
    assert exchange(provider, back["code"], verifier, redirect_uri=PAGE + "elsewhere").json()["error"] == "invalid_grant"
    back, verifier = sign_in(provider)
    assert exchange(provider, back["code"], verifier, client_id="another").json()["error"] == "invalid_client"


def test_a_redirect_address_that_is_not_registered_is_refused_on_the_providers_own_page(provider):
    for address in ("http://evil.test/", PAGE + "index.html", PAGE.rstrip("/")):
        page = httpx.get(provider.issuer + "/authorize", params=asking(provider, "v" * 43, redirect_uri=address))
        assert page.status_code == 400 and "location" not in page.headers
        assert "is not registered" in page.text
        chosen = httpx.post(provider.issuer + "/authorize", data={**asking(provider, "v" * 43, redirect_uri=address), "user": "zach"})
        assert chosen.status_code == 400 and "location" not in chosen.headers
    unknown = httpx.get(provider.issuer + "/authorize", params=asking(provider, "v" * 43, client_id="another"))
    assert unknown.status_code == 400 and "no application" in unknown.text
    assert provider.codes == {}


def test_a_refused_sign_in_and_a_request_without_pkce_go_back_to_the_page_as_errors(provider):
    back, _ = sign_in(provider, deny="yes")
    assert back == {"error": "access_denied", "error_description": "the person refused the sign-in", "state": "s-123"}

    for changed in ({"code_challenge": None}, {"code_challenge_method": "plain"}):
        back = answer(httpx.get(provider.issuer + "/authorize", params=asking(provider, "v" * 43, **changed)))
        assert back["error"] == "invalid_request" and back["state"] == "s-123"
    back = answer(httpx.get(provider.issuer + "/authorize", params=asking(provider, "v" * 43, response_type="token")))
    assert back["error"] == "unsupported_response_type"
    assert provider.codes == {}


def test_logout_signs_the_person_out_and_sends_the_browser_back_to_a_registered_address(provider):
    back, verifier = sign_in(provider, "ana")
    issued = exchange(provider, back["code"], verifier).json()
    out = httpx.get(provider.issuer + "/logout", params={"id_token_hint": issued["id_token"], "post_logout_redirect_uri": PAGE})
    assert out.status_code == 302 and out.headers["location"] == PAGE
    assert provider.signed_out == ["ana"]
    # Signed out at the provider: the renewal token is refused from then on.
    refused = httpx.post(provider.issuer + "/token", data={"grant_type": "refresh_token", "refresh_token": issued["refresh_token"]})
    assert refused.json()["error"] == "invalid_grant"

    elsewhere = httpx.get(provider.issuer + "/logout", params={"post_logout_redirect_uri": "http://evil.test/"})
    assert elsewhere.status_code == 200 and "location" not in elsewhere.headers and "Signed out" in elsewhere.text


def test_a_user_can_be_given_passes_of_another_lifetime(provider):
    provider.lifetimes = {"ana": 4}
    back, verifier = sign_in(provider, "ana")
    assert exchange(provider, back["code"], verifier).json()["expires_in"] == 4
    back, verifier = sign_in(provider, "zach")
    assert exchange(provider, back["code"], verifier).json()["expires_in"] == 300

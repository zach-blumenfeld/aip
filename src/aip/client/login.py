"""Signing in to a server that uses an identity provider: the pass the client sends in place of
a token, where it comes from and how it is renewed.

A server with an identity provider says so in `GET /health`: `access`, `{"issuer", "client_id"}`
(`aip.server.access`). The issuer is the provider's address, and its discovery document
(`{issuer}/.well-known/openid-configuration`) names the two endpoints used here. A pass comes
from one of two places:

- **A person**, with `aip login` (`login`): the device flow (RFC 8628). The client asks the
  provider's `device_authorization_endpoint` for a code, as the application `client_id` (a
  public client: no secret) with the scopes `SCOPE`, prints the address and the code, and asks
  the `token_endpoint` until the person has signed in on any browser. The pass (the access
  token), the token that renews it (the refresh token) and when the pass runs out are kept in
  the per-user config under the server's address (`aip.client.config.save_sign_in`), and
  `logout` forgets them.
- **A service account**, with `AIP_CLIENT_ID` and `AIP_CLIENT_SECRET` in the environment: the
  client-credentials exchange at the `token_endpoint`. The pass is kept in memory, for as long
  as the process runs, and fetched again when it runs out. Nothing is written.

`SignIn` is what a `Server` asks for the pass before each call (`aip.client.server`). A kept
pass within `EARLY` seconds of running out is renewed first, and the new one kept; when the
provider refuses the renewal the sign-in is forgotten and the call fails with `SignedOut`,
"signed out: run `aip login`". A pass is only ever sent to the server whose address it is kept
under. The service account comes first when its two variables are set, then the kept sign-in;
with neither, the server gets the token, as before. The client never checks a pass: the server
does. It reads the pass's body, unverified, only to show who is signed in.
"""

from __future__ import annotations

import base64
import json
import os
import time
from typing import Any, Callable

from aip.client import config
from aip.client.config import CLIENT_ID_ENV, CLIENT_SECRET_ENV
from aip.client.server import Server, ServerError

JSON = dict[str, Any]

DISCOVERY = "/.well-known/openid-configuration"
SCOPE = "openid profile email offline_access"       # `offline_access` is what asks for a renewal token
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
EARLY = 30.0                                         # renew a pass this many seconds before it runs out
SIGNED_OUT = "signed out: run `aip login`"
NOT_SIGNED_IN = "not signed in: run `aip login`"
_wait = time.sleep                                   # between two asks of the device flow


class SignInError(ServerError):
    """Signing in, or renewing a sign-in, failed. A `ServerError`, so a run that cannot be
    recorded for it goes on unrecorded like any other; it reads as its sentence alone."""

    def __init__(self, message: str, kind: str = "sign_in_failed"):
        super().__init__(401, kind, message)

    def __str__(self) -> str:
        return self.message


class SignedOut(SignInError):
    """The kept sign-in can no longer be renewed: the person signs in again."""

    def __init__(self, message: str = SIGNED_OUT):
        super().__init__(message, "signed_out")


class _Refused(Exception):
    """The provider answered with an OAuth error (`error`, `error_description`)."""

    def __init__(self, error: str, description: str = ""):
        super().__init__(description or error)
        self.error = error


class _Unanswered(Exception):
    """The provider did not answer, or not with what the protocol says."""


def _provider(method: str, url: str, form: JSON | None = None) -> JSON:
    """One call to the identity provider: the JSON it answers, `_Refused` for an OAuth error,
    `_Unanswered` when it cannot be reached or answers something else."""
    import httpx

    try:
        response = httpx.request(method, url, data=form, headers={"Accept": "application/json"}, timeout=30.0)
    except httpx.HTTPError as exc:
        raise _Unanswered(f"{url}: {exc}") from exc
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict) and response.status_code < 400 and "error" not in body:
        return body
    if isinstance(body, dict) and body.get("error") and response.status_code < 500:
        raise _Refused(str(body["error"]), str(body.get("error_description") or ""))
    raise _Unanswered(f"{url}: HTTP {response.status_code}")


def discover(issuer: str) -> JSON:
    """The identity provider's discovery document."""
    try:
        return _provider("GET", issuer.rstrip("/") + DISCOVERY)
    except (_Refused, _Unanswered) as exc:
        raise SignInError(f"the identity provider at {issuer} did not answer: {exc}") from exc


def claims(token: str | None) -> JSON:
    """The body of a pass, read without checking it (the server checks); empty when it is not a JWT."""
    try:
        body = (token or "").split(".")[1]
        read = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (IndexError, ValueError):
        return {}
    return read if isinstance(read, dict) else {}


def _name(reply: JSON) -> str | None:
    """Who a token reply is for, the way the server names them: `preferred_username`, else
    `email`, else `sub`, from the pass or else from the id token beside it."""
    for token in (reply.get("access_token"), reply.get("id_token")):
        body = claims(token)
        for field in ("preferred_username", "email", "sub"):
            if body.get(field):
                return str(body[field])
    return None


def _expires(reply: JSON) -> float:
    """When the pass of a token reply runs out, as seconds since the epoch."""
    try:
        return time.time() + float(reply["expires_in"])
    except (KeyError, TypeError, ValueError):
        pass
    try:
        return float(claims(reply.get("access_token"))["exp"])
    except (KeyError, TypeError, ValueError):
        return time.time() + 300.0


def _fresh(kept: JSON) -> bool:
    try:
        return float(kept.get("expires") or 0) - EARLY > time.time()
    except (TypeError, ValueError):
        return False


def login(server: Server, say: Callable[[str], Any] = print) -> JSON | None:
    """Sign a person in to `server` with the device flow, and keep the pass. `say` is told where
    to go and the code to enter. The answer is what was kept, without the pass and its renewal
    token (`{"server", "issuer", "user", "expires"}`), or None when the server does not use an
    identity provider: there is nothing to sign in to."""
    access = server.access()
    if not access or not access.get("issuer"):
        return None
    issuer, client_id = str(access["issuer"]), str(access.get("client_id") or "")
    found = discover(issuer)
    device_endpoint, token_endpoint = found.get("device_authorization_endpoint"), found.get("token_endpoint")
    if not device_endpoint or not token_endpoint:
        raise SignInError(f"the identity provider at {issuer} does not offer the device flow, which `aip login` uses")
    try:
        device = _provider("POST", device_endpoint, {"client_id": client_id, "scope": SCOPE})
        code, user_code, where = device["device_code"], device["user_code"], device.get("verification_uri") or device["verification_url"]
    except (_Refused, _Unanswered, KeyError) as exc:
        raise SignInError(f"the identity provider at {issuer} did not start a sign-in for the application {client_id!r}: {exc}") from exc
    say(f"to sign in to {server.url}, open {where} in any browser and enter the code {user_code}")
    if device.get("verification_uri_complete"):
        say(f"(or open {device['verification_uri_complete']}, which carries the code)")
    say(f"waiting for {issuer} ...")
    interval, deadline = _seconds(device.get("interval"), 5.0), time.monotonic() + _seconds(device.get("expires_in"), 600.0)
    while True:
        try:
            reply = _provider("POST", token_endpoint, {"grant_type": DEVICE_GRANT, "device_code": code, "client_id": client_id})
            break
        except _Refused as exc:
            if exc.error == "slow_down":
                interval += 5.0
            elif exc.error != "authorization_pending":
                why = {"access_denied": "the sign-in was refused", "expired_token": "the code ran out before anyone signed in"}
                raise SignInError(f"not signed in: {why.get(exc.error) or exc}; run `aip login` to try again") from exc
        except _Unanswered as exc:
            raise SignInError(f"not signed in: the identity provider stopped answering: {exc}") from exc
        if time.monotonic() >= deadline:
            raise SignInError("not signed in: the code ran out before anyone signed in; run `aip login` to try again")
        _wait(interval)
    if not reply.get("access_token"):
        raise SignInError(f"not signed in: the identity provider at {issuer} answered with no pass")
    kept = _keep(server.url, {"issuer": issuer, "client_id": client_id, "token_endpoint": token_endpoint}, reply)
    return {"server": server.url, "issuer": issuer, "user": kept.get("user"), "expires": kept["expires"]}


def _seconds(value: Any, default: float) -> float:
    try:
        return max(float(value), 0.0)
    except (TypeError, ValueError):
        return default


def _keep(url: str, kept: JSON, reply: JSON) -> JSON:
    """Write a token reply into the config under the server's address: the pass, the renewal
    token (the earlier one when the provider sent no new one) and when the pass runs out."""
    kept = {**kept, "user": _name(reply) or kept.get("user"), "pass": reply["access_token"],
            "renewal": reply.get("refresh_token") or kept.get("renewal"), "expires": round(_expires(reply), 3)}
    config.save_sign_in(url, {k: v for k, v in kept.items() if v is not None})
    return kept


def logout(server: Server | str) -> bool:
    """Forget the pass and the renewal token kept for this server; False when there were none."""
    return config.forget_sign_in(server.url if isinstance(server, Server) else server)


class SignIn:
    """The pass for the server at one address: `bearer` is what a `Server` sends there."""

    def __init__(self, url: str):
        self.url = url.rstrip("/")
        self._service: tuple[str, str, float] | None = None      # the service account's id, its pass, when it runs out

    def bearer(self, server: Server, renew: bool = False) -> str | None:
        """The pass to send, renewed when it is about to run out (or, with `renew`, whatever its
        age: the server has just said it ran out). None when there is no sign-in for this
        server, which then gets the token, if any."""
        client_id, secret = os.environ.get(CLIENT_ID_ENV), os.environ.get(CLIENT_SECRET_ENV)
        if client_id and secret:
            return self._service_pass(server, client_id, secret, renew)
        kept = config.sign_in(self.url)
        if kept is None:
            return None
        return kept["pass"] if _fresh(kept) and not renew else self._renewed(kept)

    def _service_pass(self, server: Server, client_id: str, secret: str, renew: bool) -> str | None:
        if self._service is not None and self._service[0] == client_id and self._service[2] - EARLY > time.time() and not renew:
            return self._service[1]
        access = server.access()
        if not access or not access.get("issuer"):
            return None                              # an open server, or one with tokens: there is nothing to sign in to
        issuer = str(access["issuer"])
        try:
            reply = _provider("POST", discover(issuer).get("token_endpoint") or "",
                              {"grant_type": "client_credentials", "client_id": client_id, "client_secret": secret})
            token = reply["access_token"]
        except _Refused as exc:
            raise SignInError(f"the identity provider at {issuer} refused the service account {client_id!r} "
                              f"({CLIENT_ID_ENV}, {CLIENT_SECRET_ENV}): {exc}") from exc
        except (_Unanswered, KeyError) as exc:
            raise SignInError(f"the identity provider at {issuer} gave the service account {client_id!r} no pass: {exc}") from exc
        self._service = (client_id, token, _expires(reply))
        return token

    def _renewed(self, kept: JSON) -> str:
        renewal = kept.get("renewal")
        try:
            if not renewal or not kept.get("token_endpoint"):
                raise _Refused("invalid_grant", "the sign-in has no renewal token")
            reply = _provider("POST", kept["token_endpoint"], {"grant_type": "refresh_token", "refresh_token": renewal,
                                                               "client_id": kept.get("client_id") or ""})
            return _keep(self.url, kept, reply)["pass"]
        except _Unanswered as exc:
            if float(kept.get("expires") or 0) > time.time():
                return kept["pass"]                  # not yet out: the provider may answer before it is
            raise SignInError(f"the sign-in could not be renewed, the identity provider did not answer: {exc}", "unreachable") from exc
        except (_Refused, KeyError) as exc:
            latest = config.sign_in(self.url)        # another `aip` may have renewed it meanwhile, with a renewal token used once
            if latest is not None and latest.get("renewal") != renewal and _fresh(latest):
                return latest["pass"]
            config.forget_sign_in(self.url)
            raise SignedOut() from exc


def current_pass(server: Server) -> str | None:
    """The pass a call to `server` would carry now, renewed if it was about to run out; None
    when nobody is signed in to it. For a program that calls the server itself, such as the
    console's launcher (`aip login --pass`)."""
    return (server.sign_in or SignIn(server.url)).bearer(server)


__all__ = ["SCOPE", "SIGNED_OUT", "NOT_SIGNED_IN", "SignIn", "SignInError", "SignedOut", "claims", "current_pass", "discover",
           "login", "logout"]

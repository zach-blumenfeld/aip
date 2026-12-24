"""A stand-in identity provider for the tests: it makes a signing key, serves the public half
the way a provider does (a discovery document that names the address of its keys), and signs a
pass with whatever a test asks for. No real identity provider is needed to run the suite, and no
key here outlives the test that made it.

    provider = Provider()
    served = Served(backend, access=provider.verifier())        # the server, told to use it
    token = provider.sign("zach", roles=["aip:run:lending_*"])   # a pass for zach
    served.request("GET", "/catalog", headers=provider.headers("zach", roles=["aip:publish"]))

`sign` takes the name (`preferred_username`), the roles, and anything a test wants wrong:
`expires_in` (negative for an expired pass), `issuer`, `audience`, `key` (another provider's
key), or `claims` to set or remove (a value of None removes one) any field of the pass. `rotate()` replaces the signing key, as a provider
does on a schedule; `keep_old=True` publishes the old key beside the new one.

`fetch` answers the provider's two documents in process, which is what `verifier()` hands the
server's `Verifier`; `serve()` answers them over HTTP on a loopback port, for a test of the
real fetch and for a client that signs in.

Over HTTP it also signs callers in, the three ways a client of AIP uses (`aip.client.login`):

    POST /device   client_id, scope            the device flow's first step: a device code and a user code
    POST /approve  user_code, user             what the person does in a browser: sign in as `user` and enter the code
    POST /token    grant_type=...              a pass for an approved device code, for a renewal (refresh) token,
                                               or for a service account's id and secret (client credentials)

And in a browser, the way a page signs someone in (the authorization-code flow with PKCE; the
console's hosted page, aip#55):

    GET  /authorize  response_type=code, client_id, redirect_uri, state, code_challenge, code_challenge_method=S256
                                               a small sign-in page: a button per user, a box for a name, and a way to refuse
    POST /authorize  the same, and user or deny  the person's choice: a redirect back to `redirect_uri` with `code` and
                                               `state`, or with `error=access_denied`
    POST /token      grant_type=authorization_code, code, redirect_uri, client_id, code_verifier
                                               a pass, a renewal token and an id token for the code, once, when the
                                               verifier is the one the challenge was made from
    GET  /logout     post_logout_redirect_uri, id_token_hint, state
                                               signs the person out (their renewal tokens are refused from then on) and
                                               redirects back

`redirects` lists the addresses a page may ask to be sent back to, exactly as it sends them (a
provider's "redirect URIs"); any other is refused on a page of the provider's own, with no
redirect. The discovery document, the keys and `/token` answer a page on any origin (CORS), as
a real provider does for the origins registered with it.

`users` maps a name to the roles their passes carry, `clients` a service account's id to its
secret and roles (`add_client`). A test stands for the person with `approve(user)` (the pending
code, or `user_code=`), or sets `auto_approve = user` so every code is approved as it is made;
`deny()` refuses one. `lifetime` is how long a pass issued at `/token` lasts, in seconds (short,
or negative, for a pass that has run out), and `lifetimes` gives one user another; `revoke(user)` makes the provider refuse that user's
renewal tokens from then on, as when an administrator signs them out. `grants` lists every
grant `/token` was asked for, in order.

As a process, for a server and a client that are processes too (the console's end-to-end suite):

    uv run python tests/provider.py --port 9455 --audience aip \
        --user zach=aip:run:lending_*,aip:audit:lending_* --user ana=aip:publish \
        --client robot:its-secret=aip:run:* --approve zach --lifetime 300 \
        --redirect http://localhost:5177/team/console/ --lifetime-of ana=4

It prints `issuer http://127.0.0.1:9455` and serves until it is stopped. `--approve` signs every
device code in as that user; without it, a code waits for `POST /approve`.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import secrets
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from aip.server.access import DISCOVERY, Access, Verifier

JSON = dict[str, Any]

ISSUER = "https://id.test/realms/aip"
AUDIENCE = "aip"
KEYS_PATH = "/keys"
DEVICE_PATH, TOKEN_PATH, APPROVE_PATH = "/device", "/token", "/approve"
AUTHORIZE_PATH, LOGOUT_PATH = "/authorize", "/logout"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"


class Refused(Exception):
    """An OAuth error reply: `{"error", "error_description"}` with a 4xx status."""

    def __init__(self, error: str, description: str = "", status: int = 400):
        super().__init__(description or error)
        self.error, self.description, self.status = error, description or error, status


class Redirect(Exception):
    """A reply that sends the browser on: 302 to `location`."""

    def __init__(self, location: str):
        super().__init__(location)
        self.location = location


def challenge_of(verifier: str) -> str:
    """The PKCE challenge (S256) of a verifier: the base64url of its SHA-256, unpadded."""
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


class Key:
    """One signing key: the private half signs, `public` is what the provider publishes."""

    def __init__(self, kid: str | None = None):
        self.kid = kid or uuid.uuid4().hex[:12]
        self.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.public: JSON = {**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.private.public_key())),
                             "kid": self.kid, "use": "sig", "alg": "RS256"}


class Provider:
    def __init__(self, issuer: str = ISSUER, audience: str = AUDIENCE):
        self.issuer, self.audience = issuer, audience
        self.key = Key()
        self.published: list[Key] = [self.key]
        self.fetched: list[str] = []                 # every address asked for, in order
        self.down = False                            # True: every fetch fails, as when the provider is unreachable
        self._http: ThreadingHTTPServer | None = None
        self.users: dict[str, list[str]] = {}        # the roles a user's passes carry when they sign in at `/token`
        self.clients: dict[str, tuple[str, list[str]]] = {}   # a service account's id -> its secret and its roles
        self.lifetime: float = 300                   # seconds a pass issued at `/token` lasts
        self.interval: int = 0                       # seconds a device-flow client is told to wait between asks
        self.auto_approve: str | None = None         # approve every device code as this user, as it is made
        self.devices: dict[str, JSON] = {}           # device code -> {"user_code", "user" (None: pending), "denied"}
        self.renewals: dict[str, str] = {}           # renewal token -> the user it renews
        self.grants: list[str] = []                  # every grant `/token` was asked for, in order
        self.lifetimes: dict[str, float] = {}        # a user whose passes last another time than `lifetime`
        self.redirects: list[str] = []               # the addresses a page may ask to be sent back to, exactly
        self.codes: dict[str, JSON] = {}             # authorization code -> {"user", "challenge", "redirect_uri"}
        self.signed_out: list[str] = []              # every user `/logout` signed out, in order

    # ------------------------------------------------------------ the server's side

    def access(self, **settings: Any) -> Access:
        """The `[access]` a server is given to use this provider."""
        return Access(**{"issuer": self.issuer, "audience": self.audience, **settings})

    def verifier(self, refetch_after: float = 0.0, **settings: Any) -> Verifier:
        """A `Verifier` that reads this provider's documents in process. `refetch_after` is 0, so
        a test may ask about an unknown key and a rotated one back to back."""
        return Verifier(self.access(**settings), fetch=self.fetch, refetch_after=refetch_after)

    # --------------------------------------------------------------- the documents

    def discovery(self) -> JSON:
        at = self.issuer.rstrip("/")
        return {"issuer": self.issuer, "jwks_uri": at + KEYS_PATH, "device_authorization_endpoint": at + DEVICE_PATH,
                "token_endpoint": at + TOKEN_PATH, "authorization_endpoint": at + AUTHORIZE_PATH,
                "end_session_endpoint": at + LOGOUT_PATH, "code_challenge_methods_supported": ["S256"]}

    def keys(self) -> JSON:
        return {"keys": [key.public for key in self.published]}

    def fetch(self, url: str) -> JSON:
        self.fetched.append(url)
        if self.down:
            raise ConnectionError(f"{url}: connection refused")
        if url == self.issuer.rstrip("/") + DISCOVERY:
            return self.discovery()
        if url == self.issuer.rstrip("/") + KEYS_PATH:
            return self.keys()
        raise LookupError(f"the stand-in provider has no document at {url}")

    def rotate(self, keep_old: bool = False) -> Key:
        """Sign with a new key from now on; the old one is no longer published unless kept."""
        self.key = Key()
        self.published = [*self.published, self.key] if keep_old else [self.key]
        return self.key

    # ------------------------------------------------------------------ the passes

    def sign(self, user: str = "zach", roles: list[str] | None = None, *, sub: str | None = None, expires_in: float = 300,
             issuer: str | None = None, audience: str | None = None, key: Key | None = None,
             roles_claim: str = "roles", claims: JSON | None = None) -> str:
        """A pass for `user` with `roles`, signed with the current key. `sub` is `id-<user>` unless given."""
        now = int(time.time())
        key = key or self.key
        body: JSON = {"iss": issuer or self.issuer, "aud": audience or self.audience, "sub": sub or f"id-{user}",
                      "preferred_username": user, "iat": now, "exp": now + int(expires_in)}
        if roles is not None:
            at = body
            *path, last = roles_claim.split(".")
            for part in path:
                at = at.setdefault(part, {})
            at[last] = list(roles)
        for name, value in (claims or {}).items():
            if value is None:
                body.pop(name, None)
            else:
                body[name] = value
        return jwt.encode(body, key.private, algorithm="RS256", headers={"kid": key.kid})

    def headers(self, user: str = "zach", roles: list[str] | None = None, **how: Any) -> dict[str, str]:
        """The `Authorization` header of a call made with such a pass."""
        return {"Authorization": f"Bearer {self.sign(user, roles, **how)}"}

    # ---------------------------------------------------------------- signing in

    def add_client(self, client_id: str, secret: str, roles: list[str] | None = None) -> None:
        """A service account: a program's identity, with an id and a secret."""
        self.clients[client_id] = (secret, list(roles or []))

    def device(self, form: JSON) -> JSON:
        """`POST /device`: start a device sign-in for the application `client_id`."""
        if form.get("client_id") != self.audience:
            raise Refused("invalid_client", f"no application {form.get('client_id')!r} is registered here", 401)
        device_code, user_code = secrets.token_urlsafe(24), f"{secrets.token_hex(2)}-{secrets.token_hex(2)}".upper()
        self.devices[device_code] = {"user_code": user_code, "user": self.auto_approve, "denied": False}
        at = self.issuer.rstrip("/")
        return {"device_code": device_code, "user_code": user_code, "verification_uri": at + "/activate",
                "verification_uri_complete": f"{at}/activate?user_code={user_code}", "expires_in": 600, "interval": self.interval}

    def pending(self) -> list[str]:
        """The user codes nobody has entered yet."""
        return [d["user_code"] for d in self.devices.values() if d["user"] is None and not d["denied"]]

    def approve(self, user: str = "zach", user_code: str | None = None) -> str:
        """The person signs in as `user` and enters the code: the pending one, or `user_code`."""
        return self._decide(user_code, user=user)

    def deny(self, user_code: str | None = None) -> str:
        """The person refuses the sign-in."""
        return self._decide(user_code, denied=True)

    def _decide(self, user_code: str | None, **decision: Any) -> str:
        for device in self.devices.values():
            if device["user_code"] == user_code or (user_code is None and device["user"] is None and not device["denied"]):
                device.update(decision)
                return device["user_code"]
        raise Refused("invalid_request", f"no sign-in is waiting for the code {user_code!r}")

    def revoke(self, user: str | None = None) -> None:
        """Refuse this user's renewal tokens (everyone's, with no user) from now on."""
        self.renewals = {token: who for token, who in self.renewals.items() if user is not None and who != user}

    def token(self, form: JSON, basic: tuple[str, str] | None = None) -> JSON:
        """`POST /token`: a pass for an approved device code, a renewal token, or a service account."""
        grant = form.get("grant_type")
        self.grants.append(str(grant))
        if grant == DEVICE_GRANT:
            device = self.devices.get(form.get("device_code") or "")
            if device is None:
                raise Refused("expired_token", "the device code is not one of this provider's, or it has been used")
            if device["denied"]:
                raise Refused("access_denied", "the person refused the sign-in")
            if device["user"] is None:
                raise Refused("authorization_pending", "nobody has entered the code yet")
            del self.devices[form["device_code"]]
            return self._issued(device["user"])
        if grant == "authorization_code":
            held = self.codes.pop(form.get("code") or "", None)                # a code is used once
            if held is None:
                raise Refused("invalid_grant", "the code is not one of this provider's, or it has been used")
            if form.get("client_id") != self.audience:
                raise Refused("invalid_client", f"no application {form.get('client_id')!r} is registered here", 401)
            if form.get("redirect_uri") != held["redirect_uri"]:
                raise Refused("invalid_grant", "redirect_uri is not the one the code was issued for")
            if challenge_of(form.get("code_verifier") or "") != held["challenge"]:
                raise Refused("invalid_grant", "code_verifier is not the one the sign-in was started with")
            user = held["user"]
            return {**self._issued(user), "id_token": self.sign(user, audience=str(form["client_id"]),
                                                                expires_in=max(self.lifetimes.get(user, self.lifetime), 300))}
        if grant == "refresh_token":
            user = self.renewals.pop(form.get("refresh_token") or "", None)     # a renewal token is used once
            if user is None:
                raise Refused("invalid_grant", "the renewal token was revoked, used before, or is not this provider's")
            return self._issued(user)
        if grant == "client_credentials":
            client_id, secret = basic or (form.get("client_id"), form.get("client_secret"))
            known = self.clients.get(client_id or "")
            if known is None or not secret or not secrets.compare_digest(known[0], secret):
                raise Refused("invalid_client", "no service account has that id and secret", 401)
            return {"access_token": self.sign(f"service-account-{client_id}", known[1], sub=f"id-{client_id}",
                                              expires_in=self.lifetime),
                    "token_type": "Bearer", "expires_in": int(self.lifetime)}
        raise Refused("unsupported_grant_type", f"the stand-in provider has no grant {grant!r}")

    def _issued(self, user: str) -> JSON:
        """A pass for a person, and a new token to renew it with."""
        renewal = secrets.token_urlsafe(24)
        self.renewals[renewal] = user
        lifetime = self.lifetimes.get(user, self.lifetime)
        return {"access_token": self.sign(user, self.users.get(user, []), expires_in=lifetime), "token_type": "Bearer",
                "expires_in": int(lifetime), "refresh_token": renewal}

    # ------------------------------------------------------------ signing in, in a browser

    def _asked(self, query: JSON) -> JSON:
        """What a page asked `/authorize` for, checked. A wrong application or an address that is not registered is
        said on the provider's own page (`Refused`): nothing is sent to an address the provider does not know.
        Anything else wrong goes back to the page as an error (`Redirect`)."""
        if query.get("client_id") != self.audience:
            raise Refused("invalid_client", f"no application {query.get('client_id')!r} is registered here")
        back = query.get("redirect_uri") or ""
        if back not in self.redirects:
            raise Refused("invalid_request", f"the redirect address {back!r} is not registered for the application "
                          f"{self.audience!r}: this provider knows {', '.join(self.redirects) or 'none'}")
        if query.get("response_type") != "code":
            raise Redirect(self._back(query, error="unsupported_response_type", error_description="response_type must be code"))
        if not query.get("code_challenge") or query.get("code_challenge_method") != "S256":
            raise Redirect(self._back(query, error="invalid_request",
                                      error_description="a code_challenge with code_challenge_method=S256 is required"))
        return {name: str(query.get(name) or "") for name in
                ("response_type", "client_id", "redirect_uri", "state", "scope", "code_challenge", "code_challenge_method")}

    @staticmethod
    def _back(query: JSON, **answer: str) -> str:
        """The page's address with the provider's answer, and the `state` the page sent, in its query."""
        if query.get("state"):
            answer["state"] = str(query["state"])
        back = str(query["redirect_uri"])
        return back + ("&" if urlsplit(back).query else "?") + urlencode(answer)

    def authorize_page(self, query: JSON, problem: str = "") -> str:
        """`GET /authorize`: the sign-in page, a form that posts the person's choice with what the page asked for."""
        asked = self._asked(query)
        hidden = "".join(f'<input type="hidden" name="{html.escape(name)}" value="{html.escape(value)}">' for name, value in asked.items())
        users = "".join(f'<button type="submit" name="user" value="{html.escape(user)}">{html.escape(user)}</button> ' for user in sorted(self.users))
        said = f'<p role="alert">{html.escape(problem)}</p>' if problem else ""
        return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Sign in (stand-in identity provider)</title></head>'
                f'<body><h1>Sign in</h1><p>The stand-in identity provider of the aip test suite, at <code>{html.escape(self.issuer)}</code>. '
                f'<code>{html.escape(asked["redirect_uri"])}</code> asks who you are.</p>{said}'
                f'<form method="post" action="{AUTHORIZE_PATH}">{hidden}<p>{users}</p>'
                f'<p><label>or a name <input name="name" autocomplete="off"></label> <button type="submit">Sign in</button></p>'
                f'<p><button type="submit" name="deny" value="yes">Refuse</button></p></form></body></html>')

    def authorize(self, form: JSON) -> str:
        """`POST /authorize`: the person's choice. The address to send the browser back to, with a code for the user
        chosen (a button's `user`, or the `name` typed) or with `error=access_denied`. A name the provider does not
        know is `Refused`: the page is shown again with the sentence."""
        asked = self._asked(form)
        if form.get("deny"):
            return self._back(asked, error="access_denied", error_description="the person refused the sign-in")
        user = str(form.get("user") or form.get("name") or "").strip()
        if user not in self.users:
            raise Refused("access_denied", f"no user {user!r} here: this provider knows {', '.join(sorted(self.users)) or 'none'}")
        code = secrets.token_urlsafe(24)
        self.codes[code] = {"user": user, "challenge": asked["code_challenge"], "redirect_uri": asked["redirect_uri"]}
        return self._back(asked, code=code)

    def logout(self, query: JSON) -> str | None:
        """`GET /logout`: sign out whoever the `id_token_hint` names (their renewal tokens are refused from then on).
        The address to send the browser back to, when it is a registered one; else None, and the provider says so
        on a page of its own."""
        hint = query.get("id_token_hint")
        if hint:
            try:
                user = jwt.decode(hint, options={"verify_signature": False}).get("preferred_username")
            except jwt.PyJWTError:
                user = None
            if user:
                self.signed_out.append(user)
                self.revoke(user)
        back = query.get("post_logout_redirect_uri")
        if not back or back not in self.redirects:
            return None
        return self._back({"redirect_uri": back, "state": query.get("state")}) if query.get("state") else back

    # ---------------------------------------------------------------- over HTTP

    def serve(self, port: int = 0) -> str:
        """Answer the two documents and sign callers in on a loopback port; the provider's issuer
        becomes that address, which is returned. `close()` stops it."""
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:                # noqa: N802
                at = urlsplit(self.path)
                query = {name: values[0] for name, values in parse_qs(at.query).items()}
                if at.path == AUTHORIZE_PATH:
                    return self.signing_in(lambda: self.page(200, provider.authorize_page(query)))
                if at.path == LOGOUT_PATH:
                    back = provider.logout(query)
                    return self.redirect(back) if back else self.page(200, "<!doctype html><title>Signed out</title><p>Signed out.</p>")
                try:
                    self.reply(200, provider.fetch(provider.issuer.rstrip("/") + self.path))
                except Exception as exc:
                    self.reply(404, {"error": str(exc)})

            def do_OPTIONS(self) -> None:            # noqa: N802
                self.send_response(204)              # a page's preflight: any origin may ask
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", self.headers.get("Access-Control-Request-Headers") or "*")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def signing_in(self, answer: Any) -> None:
                """The sign-in page's replies: a redirect back to the page, or what is wrong on the provider's own."""
                try:
                    answer()
                except Redirect as to:
                    self.redirect(to.location)
                except Refused as exc:
                    self.page(400, f"<!doctype html><title>Sign in</title><h1>Sign in</h1><p role=\"alert\">{html.escape(exc.description)}</p>")

            def page(self, status: int, text: str) -> None:
                body = text.encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def redirect(self, location: str) -> None:
                self.send_response(302)
                self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_POST(self) -> None:               # noqa: N802
                sent = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                form = {name: values[0] for name, values in parse_qs(sent).items()}
                basic = None
                if (self.headers.get("Authorization") or "").startswith("Basic "):
                    name, _, secret = base64.b64decode(self.headers["Authorization"][6:]).decode().partition(":")
                    basic = (name, secret)
                if self.path == AUTHORIZE_PATH:
                    def chosen() -> None:
                        try:
                            self.redirect(provider.authorize(form))
                        except Refused as exc:
                            if exc.error != "access_denied":
                                raise
                            self.page(200, provider.authorize_page(form, exc.description))
                    return self.signing_in(chosen)
                try:
                    if self.path == DEVICE_PATH:
                        self.reply(200, provider.device(form))
                    elif self.path == TOKEN_PATH:
                        self.reply(200, provider.token(form, basic))
                    elif self.path == APPROVE_PATH:
                        self.reply(200, {"user_code": provider.approve(form.get("user") or "zach", form.get("user_code"))})
                    else:
                        self.reply(404, {"error": f"the stand-in provider has nothing at {self.path}"})
                except Refused as exc:
                    self.reply(exc.status, {"error": exc.error, "error_description": exc.description})

            def reply(self, status: int, answer: JSON) -> None:
                body = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Access-Control-Allow-Origin", "*")       # a page on any origin may read it
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: Any) -> None:
                pass

        self._http = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.issuer = f"http://127.0.0.1:{self._http.server_address[1]}"
        threading.Thread(target=self._http.serve_forever, name="stand-in-provider", daemon=True).start()
        return self.issuer

    def close(self) -> None:
        if self._http is not None:
            self._http.shutdown()
            self._http.server_close()
            self._http = None


def main(argv: list[str] | None = None) -> int:
    """The stand-in as a process: `uv run python tests/provider.py --help`."""
    import argparse

    parser = argparse.ArgumentParser(prog="tests/provider.py", description="The stand-in identity provider of the test suite, "
                                     "on a loopback port. It prints `issuer <address>` and serves until it is stopped.")
    parser.add_argument("--port", type=int, default=0, help="the loopback port to listen on (default: any free one)")
    parser.add_argument("--audience", default=AUDIENCE, help=f"what its passes are issued for, and the application's client "
                        f"id (default {AUDIENCE}): the server's [access] audience")
    parser.add_argument("--user", action="append", default=[], metavar="NAME=ROLE,ROLE",
                        help="a user and the roles their passes carry; may be given more than once")
    parser.add_argument("--client", action="append", default=[], metavar="ID:SECRET=ROLE,ROLE",
                        help="a service account, its secret and its roles; may be given more than once")
    parser.add_argument("--approve", default=None, metavar="NAME", help="sign every device code in as this user; without it "
                        "a code waits for POST /approve (user_code, user)")
    parser.add_argument("--lifetime", type=float, default=300, metavar="SECONDS", help="how long a pass lasts (default 300)")
    parser.add_argument("--lifetime-of", action="append", default=[], metavar="NAME=SECONDS",
                        help="a user whose passes last another time; may be given more than once")
    parser.add_argument("--redirect", action="append", default=[], metavar="ADDRESS",
                        help="an address a page may ask to be sent back to after a browser sign-in (GET /authorize), "
                        "exactly as the page sends it; may be given more than once")
    args = parser.parse_args(argv)
    provider = Provider(audience=args.audience)
    for given in args.user:
        name, _, roles = given.partition("=")
        provider.users[name] = [role for role in roles.split(",") if role]
    for given in args.client:
        account, _, roles = given.partition("=")
        client_id, _, secret = account.partition(":")
        provider.add_client(client_id, secret, [role for role in roles.split(",") if role])
    for given in args.lifetime_of:
        name, _, seconds = given.partition("=")
        provider.lifetimes[name] = float(seconds)
    provider.auto_approve, provider.lifetime, provider.redirects = args.approve, args.lifetime, list(args.redirect)
    print(f"issuer {provider.serve(args.port)}", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        provider.close()
    return 0


__all__ = ["AUDIENCE", "ISSUER", "Key", "Provider", "Redirect", "Refused", "challenge_of"]


if __name__ == "__main__":
    raise SystemExit(main())

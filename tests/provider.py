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
real fetch (and, later, for a server started as its own process).
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from aip.server.access import DISCOVERY, Access, Verifier

JSON = dict[str, Any]

ISSUER = "https://id.test/realms/aip"
AUDIENCE = "aip"
KEYS_PATH = "/keys"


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
        return {"issuer": self.issuer, "jwks_uri": self.issuer.rstrip("/") + KEYS_PATH}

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

    # ---------------------------------------------------------------- over HTTP

    def serve(self, port: int = 0) -> str:
        """Answer the two documents on a loopback port; the provider's issuer becomes that address,
        which is returned. `close()` stops it."""
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:                # noqa: N802
                try:
                    body = json.dumps(provider.fetch(provider.issuer.rstrip("/") + self.path)).encode()
                    status = 200
                except Exception as exc:
                    body, status = json.dumps({"error": str(exc)}).encode(), 404
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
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


__all__ = ["AUDIENCE", "ISSUER", "Key", "Provider"]

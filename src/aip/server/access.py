"""Who a caller is, on a server that uses an identity provider.

An identity provider (Keycloak, authentik, Entra, Okta: anything that speaks OpenID Connect)
holds the users, their groups and their roles, and signs a short-lived *pass* (a JWT) for each
caller. The server keeps none of that. `[access]` in its config names the provider (`Access`),
and a `Verifier` checks each call's pass with the provider's public keys and nothing else:

- the keys come from the address in the issuer's discovery document
  (`<issuer>/.well-known/openid-configuration`, its `jwks_uri`), are kept in memory, and are
  fetched again when a pass names a key the server does not have, so a key rotated at the
  provider is picked up without a restart (at most once every `refetch_after` seconds, so a
  stream of passes naming keys that do not exist cannot make the server call the provider on
  every request);
- signature, issuer, audience and expiry are checked; a pass that fails one is refused with
  `AccessError`: `expired_token` when it is past its expiry, `invalid_token` for anything else,
  with a sentence that says which check failed;
- what comes back is a `Caller`: `user` (the pass's `preferred_username`, else `email`, else
  `sub`), `user_id` (its `sub`, which never changes) and `roles` (the strings under
  `roles_claim`, a dotted path into the pass, each replaced by what `[access.roles]` maps it to).

The key cache is the only thing kept between requests: no user, role or pass is stored.

This is the one module that uses the JWT library (`pyjwt`), and it imports it only when a
`Verifier` is built, so an open server and a server with tokens never load it.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

JSON = dict[str, Any]

DISCOVERY = "/.well-known/openid-configuration"
ROLES_CLAIM = "roles"
USER_CLAIMS = ("preferred_username", "email", "sub")
REFETCH_AFTER = 10.0                                # seconds between two fetches for an unknown key

# What a pass may be signed with: a public-key signature only. A pass signed with a shared
# secret (HS256) or with nothing (`none`) is refused whatever the provider's document says.
ALGORITHMS = ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA")

SIGN_IN = "this server uses an identity provider; run `aip login`"
CHOOSE_ONE = ("the server uses tokens or an identity provider, never both: choose one, [access] issuer or the tokens "
              "(`token`, `read_token`, [tokens])")


class AccessError(Exception):
    """A call the server cannot identify: `status` (401, or 503 when the identity provider cannot
    be asked for its keys), a `kind` and a sentence."""

    def __init__(self, kind: str, message: str, status: int = 401):
        super().__init__(message)
        self.kind, self.message, self.status = kind, message, status


@dataclass(frozen=True)
class Access:
    """`[access]` of the server's config: the identity provider and how its passes are read.

    issuer:       the provider's address, as its passes name it in `iss`
    audience:     what a pass must be issued for (`aud`); a pass for another application is refused
    client_id:    the application `aip login` signs in as, which `GET /health` hands out; the
                  audience unless set
    roles_claim:  where the pass holds the roles, a dotted path (`resource_access.aip.roles`)
    roles:        the provider's role names onto AIP's, for a provider whose names cannot hold
                  `:` or `*`; a role not in the map is read as it is
    """
    issuer: str
    audience: str
    client_id: str | None = None
    roles_claim: str = ROLES_CLAIM
    roles: Mapping[str, str] = field(default_factory=dict)

    def about(self) -> JSON:
        """What `GET /health` says under `access`: enough for a client to sign in."""
        return {"issuer": self.issuer, "client_id": self.client_id or self.audience}


@dataclass(frozen=True)
class Caller:
    """Who a pass says is calling: the name their runs are recorded under, the id that never
    changes, and their roles after the map is applied."""
    user: str
    user_id: str
    roles: frozenset[str] = frozenset()


def bearer(authorization: str | None) -> str | None:
    """The token of an `Authorization: Bearer ...` header, or None."""
    scheme, _, token = (authorization or "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


def roles_of(claims: Mapping[str, Any], access: Access) -> frozenset[str]:
    """The roles in a pass: the strings under `roles_claim` (a list, or one string of names
    separated by spaces), each mapped through `[access.roles]`."""
    value: Any = claims
    for part in access.roles_claim.split("."):
        value = value.get(part) if isinstance(value, Mapping) else None
    if isinstance(value, str):
        value = value.split()
    if not isinstance(value, (list, tuple)):
        return frozenset()
    return frozenset(access.roles.get(role, role) for role in value if isinstance(role, str) and role)


def caller_of(claims: Mapping[str, Any], access: Access) -> Caller:
    """The caller a verified pass describes."""
    user = next(str(claims[c]) for c in USER_CLAIMS if isinstance(claims.get(c), str) and claims[c])
    return Caller(user=user, user_id=str(claims["sub"]), roles=roles_of(claims, access))


def fetch_json(url: str) -> JSON:
    """GET a JSON document from the identity provider."""
    import httpx

    response = httpx.get(url, timeout=10.0, follow_redirects=True, headers={"Accept": "application/json"})
    response.raise_for_status()
    return response.json()


class Verifier:
    """Checks passes for one identity provider. `verify(token)` is the whole interface: a
    `Caller`, or `AccessError`. `fetch` gets a JSON document by its address and `clock` tells
    the time between fetches; both are replaced in tests."""

    def __init__(self, access: Access, fetch: Callable[[str], JSON] = fetch_json, refetch_after: float = REFETCH_AFTER,
                 clock: Callable[[], float] = time.monotonic):
        import jwt                                   # noqa: F401  (fail here, at start, when it is missing)

        self.access, self.fetch, self.refetch_after, self.clock = access, fetch, refetch_after, clock
        self._keys: dict[str, Any] = {}              # key id -> jwt.PyJWK
        self._fetched: float | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------- keys

    def _load(self) -> None:
        """Fetch the issuer's keys and replace the cache with them."""
        import jwt

        issuer = self.access.issuer
        try:
            discovery = self.fetch(issuer.rstrip("/") + DISCOVERY)
            address = discovery.get("jwks_uri") if isinstance(discovery, dict) else None
            if not isinstance(address, str) or not address:
                raise ValueError("its discovery document names no jwks_uri")
            found = self.fetch(address)
            keys = found.get("keys") if isinstance(found, dict) else None
            if not isinstance(keys, list):
                raise ValueError("its key document holds no keys")
        except Exception as exc:
            raise AccessError("identity_provider_unreachable",
                              f"cannot fetch the public keys of the identity provider {issuer}: {exc}", status=503) from exc
        loaded: dict[str, Any] = {}
        for entry in keys:
            if not isinstance(entry, dict) or entry.get("use", "sig") != "sig":
                continue
            try:
                loaded[str(entry.get("kid") or "")] = jwt.PyJWK.from_dict(entry)
            except jwt.PyJWTError:                    # a key type this library cannot use: not ours to check with
                continue
        self._keys, self._fetched = loaded, self.clock()

    def _key(self, kid: str) -> Any:
        """The key a pass names, fetching the issuer's keys when it is not one the server has."""
        with self._lock:
            if kid not in self._keys and (self._fetched is None or self.clock() - self._fetched >= self.refetch_after):
                self._load()
            return self._keys.get(kid)

    # ----------------------------------------------------------------- verify

    def verify(self, token: str) -> Caller:
        """The caller a pass stands for, after its signature, issuer, audience and expiry hold."""
        import jwt

        access = self.access
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise AccessError("invalid_token", f"the bearer token is not a pass from the identity provider; {SIGN_IN}") from None
        if header.get("alg") not in ALGORITHMS:
            raise AccessError("invalid_token", f"the pass is signed with {header.get('alg')!r}, which this server does not accept")
        key = self._key(str(header.get("kid") or ""))
        if key is None:
            raise AccessError("invalid_token", f"the pass is signed with a key that {access.issuer} does not publish")
        try:
            claims = jwt.decode(token, key.key, algorithms=list(ALGORITHMS), audience=access.audience, issuer=access.issuer,
                                options={"require": ["exp", "iss", "aud", "sub"]})
        except jwt.ExpiredSignatureError:
            raise AccessError("expired_token", "the pass has expired; run `aip login`") from None
        except jwt.InvalidIssuerError:
            raise AccessError("invalid_token", f"the pass was not issued by {access.issuer}") from None
        except jwt.InvalidAudienceError:
            raise AccessError("invalid_token", f"the pass was issued for another application, not for {access.audience!r}") from None
        except jwt.MissingRequiredClaimError as exc:
            raise AccessError("invalid_token", f"the pass has no {exc.claim!r}") from None
        except jwt.InvalidSignatureError:
            raise AccessError("invalid_token", "the pass's signature does not match its key") from None
        except jwt.PyJWTError as exc:
            raise AccessError("invalid_token", f"the pass is not valid: {exc}") from None
        return caller_of(claims, access)


__all__ = ["ALGORITHMS", "Access", "AccessError", "CHOOSE_ONE", "Caller", "SIGN_IN", "Verifier", "bearer", "caller_of",
           "fetch_json", "roles_of"]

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

What a caller may do is decided from those roles and the name of the procedure a call touches,
by `may(caller, action, name)`, a pure function the app asks at each route:

- `aip:publish` publishes, pins and retires any procedure and sees every procedure; not runs;
- `aip:run:<name or pattern>` finds and fetches the procedures it covers, uploads drafts of
  them and records runs of them;
- `aip:audit:<name or pattern>` reads the procedures it covers and every run of them, and
  cannot record one;
- every signed-in caller may see and run the four built-in procedures (`BUILTINS`), since
  `aip agent` cannot work without `assist`.

A pattern's `*` matches any run of characters (`covers`): `aip:run:lending_*` covers every name
that starts with `lending_`, and `aip:run:*` covers all. Roles add up and nothing takes one
away. `refusal` is the sentence a refused call is answered with: who, what, on which procedure,
and the role that would allow it.

This is the one module that uses the JWT library (`pyjwt`), and it imports it only when a
`Verifier` is built, so an open server and a server with tokens never load it.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping

JSON = dict[str, Any]

DISCOVERY = "/.well-known/openid-configuration"
ROLES_CLAIM = "roles"
USER_CLAIMS = ("preferred_username", "email", "sub")
REFETCH_AFTER = 10.0                                # seconds between two fetches for an unknown key

# What a pass may be signed with: a public-key signature only. A pass signed with a shared
# secret (HS256) or with nothing (`none`) is refused whatever the provider's document says.
ALGORITHMS = ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA")

# The roles an identity provider hands out, and the procedures every signed-in caller may run.
PUBLISH_ROLE = "aip:publish"
RUN_ROLE = "aip:run:"                                # followed by a procedure's name or a pattern
AUDIT_ROLE = "aip:audit:"
BUILTINS = frozenset({"make_procedure", "build_procedure", "edit_procedure", "assist"})

# What a call does to a procedure, which `may` answers for.
SEE = "see"                                          # find it, describe it, fetch its bundle and its graph
RUN = "run"                                          # record a run of it
DRAFT = "draft"                                      # upload a bundle of it with no revision
AUDIT = "audit"                                      # read every run of it, whoever ran it
PUBLISH = "publish"                                  # publish, pin, retire: any procedure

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


# ------------------------------------------------------------------- what a caller may do


def covers(pattern: str, name: str) -> bool:
    """Whether a role's pattern covers a procedure's name: `*` matches any run of characters
    (none included), every other character itself."""
    if not pattern:
        return False
    return re.fullmatch(".*".join(re.escape(part) for part in pattern.split("*")), name, re.DOTALL) is not None


def patterns(caller: Caller, role: str) -> tuple[str, ...]:
    """The names and patterns of the caller's `aip:run:` (`RUN_ROLE`) or `aip:audit:` (`AUDIT_ROLE`) roles."""
    return tuple(sorted(r[len(role):] for r in caller.roles if r.startswith(role) and len(r) > len(role)))


def _covered(caller: Caller, role: str, name: str) -> bool:
    return any(covers(pattern, name) for pattern in patterns(caller, role))


def may(caller: Caller, action: str, name: str | None = None) -> bool:
    """May this caller do this to the procedure of this name? `action` is `SEE`, `RUN`, `DRAFT`,
    `AUDIT` or `PUBLISH` (which takes no name: publishing is server-wide)."""
    if action == PUBLISH:
        return PUBLISH_ROLE in caller.roles
    name = name or ""
    if action == SEE:
        return (name in BUILTINS or PUBLISH_ROLE in caller.roles or _covered(caller, RUN_ROLE, name)
                or _covered(caller, AUDIT_ROLE, name))
    if action == RUN:
        return name in BUILTINS or _covered(caller, RUN_ROLE, name)
    if action == DRAFT:                              # a built-in is run as published: a copy of one needs the role
        return _covered(caller, RUN_ROLE, name)
    if action == AUDIT:
        return _covered(caller, AUDIT_ROLE, name)
    raise ValueError(f"no such action {action!r}")


def permitted(caller: Caller, action: str, names: Iterable[str]) -> list[str]:
    """The names among `names` the caller may do `action` to, in order: `permitted(caller, AUDIT,
    store.names())` is every procedure whose runs the caller may read."""
    return [name for name in names if may(caller, action, name)]


def needs(action: str, name: str | None = None) -> list[str]:
    """The roles that would allow the action, any one of them, written for this name."""
    if action == PUBLISH:
        return [PUBLISH_ROLE]
    if action == SEE:
        return [f"{RUN_ROLE}{name}", f"{AUDIT_ROLE}{name}", PUBLISH_ROLE]
    return [f"{AUDIT_ROLE if action == AUDIT else RUN_ROLE}{name}"]


def refusal(caller: Caller, action: str, name: str | None = None) -> str:
    """The sentence a refused call is answered with: who, what, which procedure, which role."""
    if action == PUBLISH:
        return f"{caller.user} may not publish, pin or retire a procedure: that needs the role `{PUBLISH_ROLE}`"
    head, _, rest = (name or "").partition("_")
    wider = f"{head}_*" if rest else "*"
    role = AUDIT_ROLE if action == AUDIT else RUN_ROLE
    pattern = f"or one whose pattern covers that name, such as `{role}{wider}`"
    if action == SEE:
        return (f"{caller.user} may not see the procedure {name!r}: that needs the role `{RUN_ROLE}{name}` or "
                f"`{AUDIT_ROLE}{name}` ({pattern}), or `{PUBLISH_ROLE}`")
    what = {RUN: "record a run of", DRAFT: "upload a draft of", AUDIT: "read other users' runs of"}[action]
    return f"{caller.user} may not {what} the procedure {name!r}: that needs the role `{role}{name}` ({pattern})"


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


__all__ = ["ALGORITHMS", "AUDIT", "AUDIT_ROLE", "Access", "AccessError", "BUILTINS", "CHOOSE_ONE", "Caller", "DRAFT", "PUBLISH",
           "PUBLISH_ROLE", "RUN", "RUN_ROLE", "SEE", "SIGN_IN", "Verifier", "bearer", "caller_of", "covers", "fetch_json", "may",
           "needs", "patterns", "permitted", "refusal", "roles_of"]

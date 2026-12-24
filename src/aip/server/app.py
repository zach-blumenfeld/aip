"""The HTTP server: the catalog of bundles and the record of runs, over either backend.

`create_app(backend)` returns a FastAPI application over a backend's `.store`
(`aip.server.store.Store`; the Relate and Neo4j backends both supply one). The server never runs
a procedure: every run is local to its client (`docs/language/runtime.md`), which posts where it
stopped. So the API is the contract `aip.client.server` lists, and nothing else:

- **catalog**: `GET /catalog` (every published name with its revisions; retire wins over pin: a
  retired revision is not pinned, 409 `retired`, and retiring the pinned one clears the pin), `GET /catalog/search`,
  `GET /catalog/{ref}` (the description as JSON, or with `Accept: application/octet-stream` the
  `.rl` itself, for `aip pull`), `POST /catalog` (the `.rl` bytes: verify the bundle, merge it by
  id, assign the next revision under its procedure's name), `POST /catalog/{name}/pin|retire`.
- **bundles**: `POST /bundles` (the `.rl` bytes: hold the bundle with no revision, a *draft*, so
  a run of a folder or a file can be recorded), `GET /bundles?drafts=` (what the store holds),
  `GET /bundles/{bundle_id}` (describe one, or hand its `.rl` back, by id).
- **graph**: `GET /catalog/{ref}/graph` and `GET /bundles/{bundle_id}/graph`: the bundle's own
  nodes and edges as JSON, the shape `aip compile --json` prints under `graph`, here with the
  source and the files' contents, so a page can draw a procedure and show its text without
  opening an `.rl`.
- **runs**: `POST /runs` (the whole run as JSON, upserted by `run_id`; the bundle it names must
  be held, else 404 `unknown_bundle`; the reply names the `user` the token stands for, which the
  server writes into the run's identity whatever the client claimed, and on a server with an
  identity provider the `user_id` beside it), `GET /runs` (newest first;
  `name`, `status`, `agent`, `session`, `user`, `draft`, `limit`), `GET /runs/{run_id}`.
  The reply also says what the store made of it: `draft` (the bundle has no revision) and the
  `revision` the bundle is published as.
- **audit**: `GET /audit` lists the named queries of `aip.server.audit`, and
  `GET /audit/{query}?name=&agent=&session=&user=&draft=&window=&limit=&repeats=&key=`
  answers one. The server keeps no query of anyone's own.
- **export**: `GET /export/runs?name=&since=&agent=&session=&user=&draft=` hands back one
  Relate file holding the runs that match and the procedures they ran (`aip export runs`).
  For both, `name` is a procedure's name or a pattern: `*` stands for any run of characters,
  so `lending_*` is every procedure whose name starts so.
- **health**: `GET /health`, with no token: `{"aip", "language", "backend", "local"}`, which is
  how a client tells an aip server from whatever else answers on a port (a local server adds its
  `pid`, and a server with an identity provider adds `access`: `{"issuer", "client_id"}`, which is
  all `aip login` needs to know). To a caller who may read here it also says `store`, where the
  catalog and the runs are kept: the Relate file's path, or the Neo4j address and never its user
  or password. A caller with no token or pass, or a bad one, gets the rest and no error.
- **whoami**: `GET /whoami`: who the server takes the caller for and what they may do,
  `{"user", "user_id", "roles", "scopes"}`. On a server with an identity provider that is what
  it read from the pass: the name, the id, and the AIP roles after `[access] roles_claim` and
  the `[access.roles]` map are applied, which only the server knows; `scopes` is null, since
  roles decide. With tokens, `user` is the token's name (null for one with none), `user_id` and
  `roles` are null and `scopes` is what the token allows, of `read`, `run` and `publish`; an
  open server answers nulls and all three scopes. The console's header shows it.

An upload is a bundle file and is treated as one: it is read and verified exactly as `aip run
file.rl` would (`aip.compiler.read_bundle`), and a file that is not a bundle, was edited, or is
of another language version is refused with the bundle error's own kind (422).

The server serves no UI: the console is its own package and calls this API like any other
client, from its own origin. So the server answers CORS for pages served from a loopback origin
(`http://localhost:<port>`, `127.0.0.1`, `[::1]`), where the console runs, and for any origin in
`allow_origins`; a page from anywhere else on the web cannot read it.

`ref` is `name`, `name@<revision>`, or `name@latest`, resolved by the store.

Errors are `{"error": {"kind", "message", "location"?, ...}}`. Auth is a bearer token. A token
has scopes (`read`: every GET; `run`: upload a draft and record runs; `publish`: publish, pin,
retire) and may have a name, which is the `user` of the runs recorded with it. With no tokens
configured the server is open, and a loopback client may call without a token either way.

A server told to use an identity provider (`access`, `aip.server.access`) has no tokens: every
call but `GET /health` carries a pass the provider signed, loopback callers included, and the
`user` and `user_id` of a run come from it. No pass is 401 `missing_token`, a pass past its
expiry 401 `expired_token`, and one that fails any other check 401 `invalid_token`.

On such a server the roles in the pass decide every call, by the name of the procedure it touches
(`aip.server.access.may`; the scopes above belong to tokens and are not looked at):

- the lists (`GET /catalog`, `/catalog/search`, `/bundles`) hold what the caller may run or audit,
  everything for `aip:publish`, and always the built-ins;
- a reference or a bundle, its `.rl` and its graph: run or audit on its procedure's name, or
  `aip:publish`, or a built-in;
- publish, pin, retire: `aip:publish`;
- a draft (`POST /bundles`): run on the uploaded bundle's procedure name;
- `POST /runs`: run on the name of the bundle's procedure, which is the name the run is recorded
  under whatever the client wrote; a built-in needs only a pass;
- `GET /runs`: the caller's own runs (by `user_id`) and every run of the names they may audit;
  `GET /runs/{run_id}`: the caller's own run, or audit on its procedure's name;
- the audit queries and the export answer about the procedures that `name` asks for and the
  caller may audit (`scope`): everything they may audit when nothing is named; 403 for a name or
  a pattern wholly outside their roles, never an empty answer; and for less than was asked, the
  part they may, with the header `X-AIP-Covered` listing the procedure names it covered. The
  list of queries (`GET /audit`) needs an `aip:audit:` role, any one.

A call the roles do not allow is 403 `forbidden`, with a sentence that names the role it needs
and the procedure, and the same under `needs` (the roles, any one of which would do) and
`procedure`.
"""

from __future__ import annotations

import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from aip.compiler.bundle import BUNDLE_SUFFIX, Bundle, BundleError
from aip.server import audit
from aip.server import access as roles
from aip.server.access import CHOOSE_ONE, SIGN_IN, Access, AccessError, Caller, Verifier, bearer
from aip.server.store import InvalidRun, NotFound, RetiredRevision, UnknownBundle

JSON = dict[str, Any]

READ, RUN, PUBLISH = "read", "run", "publish"
ALL_SCOPES = frozenset({READ, RUN, PUBLISH})
LOOPBACK = {"127.0.0.1", "::1", "localhost"}
BUNDLE_MEDIA_TYPE = "application/octet-stream"

# Pages the server answers CORS for without being told: the console runs on the user's machine.
# The header that lists the procedure names an audit answer or an export covered, when the
# caller's roles left out some of what was asked: names separated by ", " (a name holds no comma).
COVERED = "X-AIP-Covered"
LOOPBACK_ORIGINS = r"https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?"


@dataclass(frozen=True)
class Token:
    """What a bearer token grants, and the name its runs are recorded under."""
    scopes: frozenset[str] = ALL_SCOPES
    name: str | None = None


class ApiError(Exception):
    """An error the API reports in its envelope."""

    def __init__(self, status: int, kind: str, message: str, location: str | None = None, **extra: Any):
        super().__init__(message)
        self.status, self.kind, self.message, self.location, self.extra = status, kind, message, location, extra

    def body(self) -> JSON:
        error: JSON = {"kind": self.kind, "message": self.message}
        if self.location is not None:
            error["location"] = self.location
        error.update(self.extra)
        return {"error": error}


class RevisionBody(BaseModel):
    revision: str | int | None = None


def since_of(value: str | None) -> str | None:
    """`since` as the store compares it: an ISO 8601 date or timestamp, checked."""
    if value is None or not value.strip():
        return None
    from datetime import datetime

    try:
        datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        raise ApiError(422, "invalid_request", f"since is a date or a timestamp (2026-11-01, 2026-11-01T09:00:00), not {value!r}") from None
    return value.strip()


def describe_bundle(bundle: Bundle) -> JSON:
    """The description stored with a bundle, the one `aip info` prints for a folder: computed
    once, when the bundle arrives, by loading it as a run would."""
    from aip.model import Procedure
    from aip.sdk import describe_procedure

    with Procedure.load(bundle) as procedure:
        return describe_procedure(procedure)


def read_upload(data: bytes) -> Bundle:
    """The bundle in an upload, verified; `ApiError` 422 with the bundle error's kind otherwise."""
    from aip.compiler import read_bundle
    from aip.compiler.relate import RelateMissing

    if not data:
        raise ApiError(422, "not_a_bundle", f"the upload is empty; send the bytes of an {BUNDLE_SUFFIX} bundle")
    with tempfile.TemporaryDirectory(prefix="aip-upload-") as tmp:
        path = Path(tmp) / f"upload{BUNDLE_SUFFIX}"
        path.write_bytes(data)
        try:
            return read_bundle(path)
        except BundleError as exc:
            raise ApiError(422, exc.code, exc.message.replace(str(path), "the upload")) from exc
        except RelateMissing as exc:
            raise ApiError(500, "internal", str(exc)) from exc


def create_app(backend: Any, tokens: dict[str, Token | set[str] | frozenset[str]] | None = None, localhost_open: bool = True,
               allow_origins: list[str] | None = None, builtins: bool = True, local: bool = False,
               access: Access | Verifier | None = None) -> FastAPI:
    """Build the server over `backend`.

    tokens:          bearer token -> `Token` (or just its scopes); empty or None means no auth
    localhost_open:  a loopback client needs no token even when tokens are configured
    allow_origins:   origins besides loopback ones whose pages may call this server (CORS)
    builtins:        publish the package's built-in bundles this store has not been offered yet
    local:           this is the server a client started for itself (`aip server --local`); `GET /health` says so
    access:          the identity provider whose passes say who is calling (`[access]` of the config, or
                     a `Verifier` built over it), in place of `tokens`: giving both is a `ValueError`

    `app.state.last_request` is the monotonic time of the last request, which is how a local
    server knows it has been idle.
    """
    store = backend.store
    known = {t: v if isinstance(v, Token) else Token(frozenset(v)) for t, v in (tokens or {}).items()}
    if access is not None and known:
        raise ValueError(CHOOSE_ONE)
    verifier = Verifier(access) if isinstance(access, Access) else access
    if builtins:
        from aip.server.builtins import publish_builtins

        publish_builtins(store)

    app = FastAPI(title="aip server", version="0.9", docs_url=None, redoc_url=None)
    app.add_middleware(CORSMiddleware, allow_origins=list(allow_origins or []), allow_origin_regex=LOOPBACK_ORIGINS,
                       allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Authorization", "Content-Type", "Accept"],
                       expose_headers=[COVERED])

    app.state.last_request = time.monotonic()

    @app.middleware("http")
    async def _stamp(request: Request, call_next):
        app.state.last_request = time.monotonic()
        return await call_next(request)

    # ------------------------------------------------------------------ errors

    def answer(error: ApiError) -> JSONResponse:
        return JSONResponse(error.body(), status_code=error.status)

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError):
        return answer(exc)

    @app.exception_handler(AccessError)
    async def _access_error(_: Request, exc: AccessError):
        return answer(ApiError(exc.status, exc.kind, exc.message))

    @app.exception_handler(UnknownBundle)
    async def _unknown_bundle(_: Request, exc: UnknownBundle):
        return answer(ApiError(404, "unknown_bundle", str(exc)))

    @app.exception_handler(NotFound)
    async def _not_found(_: Request, exc: NotFound):
        return answer(ApiError(404, "not_found", str(exc)))

    @app.exception_handler(RetiredRevision)
    async def _retired(_: Request, exc: RetiredRevision):
        return answer(ApiError(409, "retired", str(exc)))

    @app.exception_handler(InvalidRun)
    async def _invalid_run(_: Request, exc: InvalidRun):
        return answer(ApiError(422, "invalid_request", str(exc)))

    @app.exception_handler(audit.InvalidQuery)
    async def _invalid_query(_: Request, exc: audit.InvalidQuery):
        return answer(ApiError(422, "invalid_request", str(exc)))

    @app.exception_handler(RequestValidationError)
    async def _invalid_request(_: Request, exc: RequestValidationError):
        detail = "; ".join(".".join(str(p) for p in e["loc"]) + ": " + e["msg"] for e in exc.errors())
        return answer(ApiError(422, "invalid_request", detail))

    @app.exception_handler(Exception)
    async def _internal(_: Request, exc: Exception):
        return answer(ApiError(500, "internal", f"{type(exc).__name__}: {exc}"))

    # -------------------------------------------------------------------- auth

    def token_of(request: Request) -> Token:
        if not known:
            return Token()
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() == "bearer" and token.strip():
            if token.strip() in known:
                return known[token.strip()]
            raise ApiError(401, "invalid_token", "the bearer token is not recognised")
        if localhost_open and request.client is not None and request.client.host in LOOPBACK:
            return Token()
        raise ApiError(401, "missing_token", "a bearer token is required")

    def caller_of(request: Request) -> Caller | None:
        """Who the call's pass says is calling, on a server with an identity provider (checked once
        a request); None on an open server or one with tokens, where `token_of` answers."""
        if verifier is None:
            return None
        if getattr(request.state, "caller", None) is None:
            token = bearer(request.headers.get("authorization"))
            if token is None:
                raise ApiError(401, "missing_token", SIGN_IN)
            request.state.caller = verifier.verify(token)
        return request.state.caller

    def allow(request: Request, action: str, name: str | None = None) -> Caller | None:
        """On a server with an identity provider, the caller, after their roles allow `action` on
        the procedure `name` (403 `forbidden` otherwise, saying which role is missing); None on
        any other server, where the token's scope has already decided."""
        caller = caller_of(request)
        if caller is not None and not roles.may(caller, action, name):
            extra = {} if name is None else {"procedure": name}
            raise ApiError(403, "forbidden", roles.refusal(caller, action, name), needs=roles.needs(action, name), **extra)
        return caller

    def auditor(request: Request) -> Caller | None:
        """The caller, who holds an audit role (what the audit queries and the export ask for)."""
        caller = caller_of(request)
        if caller is not None and not roles.patterns(caller, roles.AUDIT_ROLE):
            raise ApiError(403, "forbidden", f"{caller.user} may not ask the audit queries or export runs: that needs an "
                           f"`{roles.AUDIT_ROLE}` role, such as `{roles.AUDIT_ROLE}*`", needs=[f"{roles.AUDIT_ROLE}*"])
        return caller

    def scope(request: Request, name: str | None) -> tuple[list[str] | None, list[str] | None]:
        """What an audit query or an export asked about `name` answers about: the procedure names
        (None: every one), and the names to say it covered (`COVERED`), when that is less than
        was asked. `name` is nothing, a procedure's name, or a pattern (`*` is any run of
        characters), which stands for the procedures the store holds that it covers.

        On an open server or one with tokens that is the whole of it. On a server with an
        identity provider the answer is about what `name` asks for and the caller may audit:
        - one name: the caller may audit it, or 403;
        - nothing named: every procedure the caller may audit (403 without an audit role);
        - a pattern: the procedures it covers that the caller may audit. 403 when it lies wholly
          outside their roles: it covers procedures and none is theirs, or it covers none and no
          role of theirs covers the pattern itself (so `hr_*` is refused to an auditor of
          `lending_*` whether or not the store holds an `hr_` procedure, and is an empty answer
          to an auditor of `*` when it holds none). A refusal, never an empty answer, which
          would read as "nothing found".
        The covered names are given when the roles left something out: the store holds a
        procedure that was asked about (any, when nothing was named) and that the caller may
        not audit. An answer about everything asked says nothing more."""
        caller = caller_of(request)
        if name is not None and "*" not in name:
            allow(request, roles.AUDIT, name)
            return [name], None
        asked = audit.names_asked(store, name)
        if caller is None:
            return asked, None
        mine = roles.patterns(caller, roles.AUDIT_ROLE)
        if asked is None:
            auditor(request)
            asked = store.names()
        allowed = roles.permitted(caller, roles.AUDIT, asked)
        if name is not None and not allowed and not any(roles.covers(pattern, name) for pattern in mine):
            raise ApiError(403, "forbidden", f"{caller.user} may not read other users' runs of any procedure matching {name!r}: "
                           f"that needs an `{roles.AUDIT_ROLE}` role that covers one, such as `{roles.AUDIT_ROLE}{name}`",
                           needs=[f"{roles.AUDIT_ROLE}{name}"], procedure=name)
        return allowed, (allowed if len(allowed) < len(asked) else None)

    def covered_header(covered: list[str] | None) -> dict[str, str]:
        return {} if covered is None else {COVERED: ", ".join(covered)}

    def require(scope: str):
        """What a route needs before it starts. With tokens, the scope. With an identity provider,
        a pass, and `aip:publish` where the scope is `publish`; every other route asks `allow`
        itself, once it knows the name of the procedure the call touches."""
        def check(request: Request) -> None:
            if caller_of(request) is not None:
                if scope == PUBLISH:
                    allow(request, roles.PUBLISH)
                return
            if scope not in token_of(request).scopes:
                raise ApiError(403, "forbidden", f"this call needs the {scope!r} scope")
        return Depends(check)

    def reads(request: Request) -> bool:
        """Whether the caller would pass `require(READ)`, asked without refusing anyone: `GET
        /health` answers every caller, and tells this much more to one who may read."""
        try:
            return caller_of(request) is not None or READ in token_of(request).scopes
        except (ApiError, AccessError):
            return False

    def seen(request: Request, rows: list[JSON]) -> list[JSON]:
        """The rows of a list (each with a `name`) the caller may see; all of them on a server
        with no identity provider."""
        caller = caller_of(request)
        return rows if caller is None else [row for row in rows if roles.may(caller, roles.SEE, row["name"])]

    def resolve(ref: str) -> tuple[str, str, str]:
        try:
            return store.resolve(ref)
        except ValueError as exc:
            raise ApiError(422, "invalid_request", str(exc)) from exc

    def bundle_reply(request: Request, bundle_id: str, filename: str, described: JSON):
        if BUNDLE_MEDIA_TYPE in request.headers.get("accept", ""):
            return Response(content=store.bundle_file(bundle_id), media_type=BUNDLE_MEDIA_TYPE,
                            headers={"Content-Disposition": f'attachment; filename="{filename}{BUNDLE_SUFFIX}"'})
        return described

    # ------------------------------------------------------------------- health

    @app.get("/health")
    def health(request: Request) -> JSON:
        from importlib.metadata import version

        from aip.compiler import LANGUAGE_VERSION

        about = {"aip": version("agent-instruction-protocol"), "language": LANGUAGE_VERSION,
                 "backend": getattr(backend, "kind", None), "local": local}
        if local:                                    # loopback only: the client that started it may stop it
            about["pid"] = os.getpid()
        if verifier is not None:                     # where a client signs in, and as which application
            about["access"] = verifier.access.about()
        location = getattr(backend, "location", None)
        if location and reads(request):              # where the catalog and the runs are kept: not for a stranger
            about["store"] = location
        return about

    @app.get("/whoami", dependencies=[require(READ)])
    def whoami(request: Request) -> JSON:
        caller = caller_of(request)
        if caller is None:
            token = token_of(request)
            return {"user": token.name, "user_id": None, "roles": None, "scopes": sorted(token.scopes)}
        return {"user": caller.user, "user_id": caller.user_id, "roles": sorted(role for role in caller.roles if role.startswith("aip:")),
                "scopes": None}

    # ------------------------------------------------------------------ catalog

    @app.get("/catalog", dependencies=[require(READ)])
    def list_catalog(request: Request) -> list[JSON]:
        return seen(request, store.catalog())

    @app.get("/catalog/search", dependencies=[require(READ)])
    def search(request: Request, q: str = Query(""), limit: int = Query(10, ge=1, le=100)) -> list[JSON]:
        if caller_of(request) is None:
            return store.search(q, limit)
        return seen(request, store.search(q, len(store.catalog()) or 1))[:limit]   # the best `limit` of what the caller may see

    @app.post("/catalog", dependencies=[require(PUBLISH)])
    async def publish(request: Request) -> JSON:
        data = await request.body()

        def work() -> JSON:
            bundle = read_upload(data)
            return store.publish(bundle, describe_bundle(bundle))
        return await run_in_threadpool(work)

    @app.get("/catalog/{ref}", dependencies=[require(READ)])
    def info(ref: str, request: Request):
        allow(request, roles.SEE, ref.partition("@")[0])
        name, revision, bundle_id = resolve(ref)
        return bundle_reply(request, bundle_id, f"{name}@{revision}", store.describe(f"{name}@{revision}"))

    def graph_reply(bundle_id: str, about: JSON) -> JSON:
        return {**about, "bundle_id": bundle_id, "graph": store.bundle_graph(bundle_id).to_dict()}

    @app.get("/catalog/{ref}/graph", dependencies=[require(READ)])
    def revision_graph(ref: str, request: Request) -> JSON:
        allow(request, roles.SEE, ref.partition("@")[0])
        name, revision, bundle_id = resolve(ref)
        return graph_reply(bundle_id, {"name": name, "revision": revision, "draft": False})

    @app.post("/catalog/{name}/pin", dependencies=[require(PUBLISH)])
    def pin(name: str, body: RevisionBody) -> JSON:
        revision = None if body.revision is None else str(body.revision)
        store.pin(name, revision)
        return {"name": name, "pinned": revision}

    @app.post("/catalog/{name}/retire", dependencies=[require(PUBLISH)])
    def retire(name: str, body: RevisionBody) -> JSON:
        if body.revision is None:
            raise ApiError(422, "invalid_request", "retire needs a revision")
        store.retire(name, str(body.revision))
        return {"name": name, "revision": str(body.revision), "retired": True}

    # ------------------------------------------------------------------ bundles

    @app.post("/bundles", dependencies=[require(RUN)])
    async def upload(request: Request) -> JSON:
        data = await request.body()

        def work() -> JSON:
            bundle = read_upload(data)
            allow(request, roles.DRAFT, bundle.name)
            return store.draft(bundle, describe_bundle(bundle))
        return await run_in_threadpool(work)

    @app.get("/bundles", dependencies=[require(READ)])
    def list_bundles(request: Request, drafts: bool | None = Query(None)) -> list[JSON]:
        return seen(request, store.bundles(drafts))

    @app.get("/bundles/{bundle_id}", dependencies=[require(READ)])
    def bundle(bundle_id: str, request: Request):
        if caller_of(request) is not None:
            allow(request, roles.SEE, store.bundle_name(bundle_id))
        return bundle_reply(request, bundle_id, bundle_id[:12], store.describe_bundle(bundle_id))

    @app.get("/bundles/{bundle_id}/graph", dependencies=[require(READ)])
    def bundle_graph(bundle_id: str, request: Request) -> JSON:
        about = store.describe_bundle(bundle_id)
        allow(request, roles.SEE, about["name"])
        return graph_reply(bundle_id, {"name": about["name"], "revision": about["revision"], "draft": about["draft"]})

    # --------------------------------------------------------------------- runs

    @app.post("/runs", dependencies=[require(RUN)])
    def record(body: JSON, request: Request) -> JSON:
        caller = caller_of(request)
        if caller is None:
            return store.record(dict(body), user=token_of(request).name)
        run = dict(body)
        bundle_id = run.get("bundle_id")
        if isinstance(bundle_id, str) and store.has_bundle(bundle_id):   # anything else, the store refuses in its own words
            run["name"] = store.bundle_name(bundle_id)                   # the name access is decided on is the bundle's
            allow(request, roles.RUN, run["name"])
        return store.record(run, user=caller.user, user_id=caller.user_id)

    @app.get("/runs", dependencies=[require(READ)])
    def list_runs(request: Request, name: str | None = Query(None), status: str | None = Query(None),
                  agent: str | None = Query(None), session: str | None = Query(None), user: str | None = Query(None),
                  draft: bool | None = Query(None), limit: int = Query(50, ge=1, le=1000)) -> list[JSON]:
        caller = caller_of(request)
        if caller is None:
            return store.runs(name=name, status=status, agent=agent, session=session, user=user, draft=draft, limit=limit)
        return store.runs(name=name, status=status, agent=agent, session=session, user=user, draft=draft, limit=limit,
                          names=roles.permitted(caller, roles.AUDIT, store.names()), owner=caller.user_id)

    @app.get("/runs/{run_id}", dependencies=[require(READ)])
    def get_run(run_id: str, request: Request) -> JSON:
        run = store.run(run_id)
        caller = caller_of(request)
        if caller is not None and (run.get("identity") or {}).get("user_id") != caller.user_id:
            allow(request, roles.AUDIT, run.get("name") or "")
        return run

    # -------------------------------------------------------------------- audit

    @app.get("/audit", dependencies=[require(READ)])
    def list_audit(request: Request) -> list[JSON]:
        auditor(request)
        return [{**row, "path": f"/audit/{row['query']}"} for row in audit.listing()]

    @app.get("/audit/{query}", dependencies=[require(READ)])
    def audit_query(query: str, request: Request, response: Response, name: str | None = Query(None), agent: str | None = Query(None),
                    session: str | None = Query(None), user: str | None = Query(None), draft: bool | None = Query(None),
                    window: int = Query(audit.DEFAULT_WINDOW, ge=1, le=100000), limit: int = Query(audit.DEFAULT_LIMIT, ge=1, le=10000),
                    repeats: int = Query(audit.DEFAULT_REPEATS, ge=0, le=100000), key: str | None = Query(None)) -> list[JSON]:
        if query not in audit.QUERIES:
            auditor(request)
            raise ApiError(404, "not_found", f"no audit query {query!r}; GET /audit lists them")
        names, covered = scope(request, name)
        response.headers.update(covered_header(covered))
        return audit.run(store, query, names=names, agent=agent, session=session, user=user, draft=draft, window=window,
                         limit=limit, repeats=repeats, key=key)

    # ------------------------------------------------------------------- export

    @app.get("/export/runs", dependencies=[require(READ)])
    def export_runs(request: Request, name: str | None = Query(None), since: str | None = Query(None), agent: str | None = Query(None),
                    session: str | None = Query(None), user: str | None = Query(None), draft: bool | None = Query(None)):
        names, covered = scope(request, name)
        with tempfile.TemporaryDirectory(prefix="aip-export-") as tmp:
            path = Path(tmp) / f"runs{BUNDLE_SUFFIX}"
            counted = store.export_runs(path, names=names, since=since_of(since), agent=agent, session=session, user=user, draft=draft)
            return Response(content=path.read_bytes(), media_type=BUNDLE_MEDIA_TYPE,
                            headers={"Content-Disposition": f'attachment; filename="runs{BUNDLE_SUFFIX}"',
                                     "X-AIP-Runs": str(counted["runs"]), "X-AIP-Bundles": str(counted["bundles"]),
                                     "X-AIP-Procedures": str(counted["procedures"]), **covered_header(covered)})

    app.state.backend = backend
    return app


__all__ = ["ALL_SCOPES", "ApiError", "PUBLISH", "READ", "RUN", "Token", "create_app", "describe_bundle", "read_upload"]

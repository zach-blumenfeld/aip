"""The real server, in process, for the client's tests: `aip.server.app.create_app` over an
in-memory Relate store behind FastAPI's test client, standing in for an httpx session:
`Server(url, session=Served())`. Until S1 this was a fake speaking the client's contract; the
contract's own tests are `tests/server/test_contract.py`, which run the same app over both
backends.

`requests` lists every call made, and `runs[run_id]` is the server's record of a run, so a test
can say what the client sent and what the store kept. The catalog starts empty: the bundles the
package ships (`make_procedure`) are not published here unless a test asks (`builtins=True`), so
a test's catalog holds what the test published.

A server is in one of three states (`STATES`): open, with tokens, or with an identity provider.
`serve(state)` is a server in that state with one caller who may do everything, `zach`: what
the client sends for them is `served.token` (nothing, the token `secret`, or a pass from the
stand-in provider of `tests/provider.py` with `EVERYTHING`), and `served.identity(...)` is the
identity such a server writes on their runs. The `server_state` fixture of `tests/conftest.py`
runs a test once in each state, which is how the client's tests are held to all three."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from aip.server.app import Token, create_app
from aip.server.backends.relate import RelateBackend

JSON = dict[str, Any]

STATES = ("open", "tokens", "provider")
EVERYTHING = ("aip:publish", "aip:run:*", "aip:audit:*")     # the roles of a caller who may do everything


class DownSession:
    """A session whose server is down: every request raises."""

    def request(self, method: str, path: str, **kwargs: Any):
        import httpx

        raise httpx.ConnectError(f"[Errno 61] Connection refused ({method} {path})")


class _Runs:
    def __init__(self, store):
        self.store = store

    def __getitem__(self, run_id: str) -> JSON:
        return self.store.run(run_id)


class Served:
    """`token_names` maps a bearer token to the user it stands for (every scope); `tokens` gives
    the `Token`s outright; with neither the server is open."""

    def __init__(self, backend: Any = None, token_names: dict[str, str] | None = None, tokens: dict[str, Token] | None = None,
                 **options: Any):
        self.backend = backend if backend is not None else RelateBackend(":memory:")
        self.store = self.backend.store
        tokens = {**{token: Token(name=name) for token, name in (token_names or {}).items()}, **(tokens or {})}
        options.setdefault("builtins", False)
        self.app = create_app(self.backend, tokens=tokens, **options)
        self.http = TestClient(self.app)
        self.requests: list[tuple[str, str]] = []
        self.runs = _Runs(self.store)
        self.state = "provider" if options.get("access") is not None else "tokens" if tokens else "open"
        self.token: str | None = None            # what a client sends to be `user` (set by `serve`)
        self.user: str | None = None             # who the server says that is; nobody on an open server
        self.user_id: str | None = None          # and their id, which only an identity provider gives
        self.provider: Any = None

    def identity(self, **fields: Any) -> JSON:
        """The identity this server writes on a run of `serve`'s caller: the fields the client
        sent (`agent`, `session`, ...), the server's `user`, and `user_id` where there is one."""
        return {**fields, "user": self.user, **({"user_id": self.user_id} if self.user_id else {})}

    def request(self, method: str, path: str, **kwargs: Any):
        self.requests.append((method, path))
        return self.http.request(method, path, **kwargs)

    def close(self) -> None:
        self.http.close()
        self.backend.close()
        if self.provider is not None:
            self.provider.close()


def serve(state: str = "tokens", user: str = "zach", backend: Any = None, **options: Any) -> Served:
    """A server in one of the three `STATES`, and the one caller the tests act as, who may do
    everything there: anyone on an open server, the holder of the token `secret` (named `user`)
    on a server with tokens, and on a server with an identity provider `user` signed in with a
    pass that holds `EVERYTHING`."""
    if state == "open":
        return Served(backend, **options)
    if state == "tokens":
        served = Served(backend, token_names={"secret": user}, **options)
        served.token, served.user = "secret", user
        return served
    assert state == "provider", f"a server is open, has tokens or has a provider, not {state!r}"
    from provider import Provider

    provider = Provider()
    served = Served(backend, access=provider.verifier(), **options)
    served.provider, served.user, served.user_id = provider, user, f"id-{user}"
    served.token = provider.sign(user, list(EVERYTHING), expires_in=3600)
    return served


class Model:
    """Stands in for `TypeSafeClient` where every question is a `true_or_false`: each holds with
    probability `sure`, a number or a function of the state the step read and the question's
    own instruction (in a batch, each pass's copy of the question has its own)."""

    def __init__(self, sure: Any = 0.9, name: str = "jev-1"):
        self.sure, self.name = sure, name
        self.calls: list = []

    def system_one(self, state, questions, **_):
        self.calls.append((state, questions))
        answers = {name: {"type": "noul", "noul": self.sure(state["state"], q.instructions) if callable(self.sure) else self.sure}
                   for name, q in questions.items()}
        return {"model": self.name, "usage": {"input_tokens": 1, "output_tokens": 1}, "answers": answers}


class BillingModel:
    """Stands in for `TypeSafeClient` on `billing-support`: billing is clear (noul 0.97) and the
    tone is `calm` with probability `calm_p`."""

    def __init__(self, calm_p: float = 0.9, name: str = "jev-1"):
        self.calm_p, self.name = calm_p, name

    def system_one(self, state, questions, **_):
        angry_p = round(1 - self.calm_p, 6)
        return {"model": self.name, "usage": {"input_tokens": 1, "output_tokens": 1},
                "answers": {"billing": {"type": "noul", "noul": 0.97},
                            "tone": {"type": "choice", "choice": "calm" if self.calm_p >= 0.5 else "angry",
                                     "confidence": max(self.calm_p, angry_p), "probabilities": {"angry": angry_p, "calm": self.calm_p}}}}

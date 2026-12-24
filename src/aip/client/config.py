"""Where the client points and who is running: the per-user config file and the environment.

`~/.config/aip/config.json` (`AIP_CONFIG` moves it; `aip config` writes it) holds the server
(a URL, or `local` for the server on this machine that is started when needed,
`aip.client.local`), its bearer token, the decision model (`decision_model: {url, api_key}`) and the default
batch size. The environment overrides each: `AIP_SERVER`, `AIP_TOKEN`, `AIP_DECISION_MODEL`,
`AIP_DECISION_MODEL_KEY`, `AIP_BATCH`. The two decision-model variables override the file even
when set to nothing: `AIP_DECISION_MODEL_KEY=` is "no key for this command" (and with
`AIP_DECISION_MODEL=` beside it when the file names an endpoint, no model at all), which is how
to run without the configured model. The decision model is an endpoint with the TypeSafe API
shape (plan question 7): the URL defaults to TypeSafe's and the key is the endpoint's; a model
is configured when either is set, and with none every `Decide` fails the run
(`no_decision_model`) until one is. With no server, runs work but are not recorded; `AIP_SERVER=none`
says so for one command whatever the file holds. `aip agent` has its own block (`agent: {model_uri,
model_name, model_key}`; `AIP_AGENT_MODEL_URI`, `AIP_AGENT_MODEL_NAME`, `AIP_AGENT_MODEL_KEY`): the
chat model `aip agent` asks at each pause of the runs it drives (`aip.agent`, `docs/agent.md`), an
endpoint with the OpenAI Chat Completions shape. None of the three has a default: `aip agent` needs
all of them and says which are missing. The runtime never calls it. `script_timeout`
(`AIP_SCRIPT_TIMEOUT`) is the seconds one script may run, wherever a script runs; 300 by
default. The identity
of a run (`agent`, `session`; runtime.md, The record) comes from `--agent` / `AIP_AGENT` and
`--session` / `AIP_SESSION`; `user` is the server's to fill from the token.

A server that uses an identity provider takes a pass in place of a token (`aip.client.login`).
`sign_in` in the file holds one entry per server address, `{issuer, client_id, token_endpoint,
user, pass, renewal, expires}`: the pass `aip login` was given for that server, the token that
renews it and when it runs out. A pass is sent to the address it is kept under and to no other,
so pointing the client at another server leaves it where it is, unused. `AIP_CLIENT_ID` and
`AIP_CLIENT_SECRET` are a service account's: with both set the client fetches a pass of its own
and nothing is written here.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aip.model.engine import DEFAULT_BATCH
from aip.model.typesafe import DEFAULT_URL, KEY_ENV, URL_ENV
from aip.model.types import DECISION_MODEL_HINT

JSON = dict[str, Any]

CONFIG_ENV = "AIP_CONFIG"
SERVER_ENV, TOKEN_ENV, BATCH_ENV = "AIP_SERVER", "AIP_TOKEN", "AIP_BATCH"
AGENT_ENV, SESSION_ENV = "AIP_AGENT", "AIP_SESSION"
CLIENT_ID_ENV, CLIENT_SECRET_ENV = "AIP_CLIENT_ID", "AIP_CLIENT_SECRET"
SIGN_IN = "sign_in"
DECISION_MODEL_ENV, DECISION_MODEL_KEY_ENV = URL_ENV, KEY_ENV
AGENT_MODEL_URI_ENV, AGENT_MODEL_NAME_ENV, AGENT_MODEL_KEY_ENV = "AIP_AGENT_MODEL_URI", "AIP_AGENT_MODEL_NAME", "AIP_AGENT_MODEL_KEY"
# What `aip agent` needs, none with a default: (what it is called, the `aip config agent` flag, the variable).
AGENT_NEEDS = (("model uri", "--model-uri URL", AGENT_MODEL_URI_ENV), ("model name", "--model-name NAME", AGENT_MODEL_NAME_ENV),
               ("model key", "--model-key KEY", AGENT_MODEL_KEY_ENV))


def _listed(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def agent_hint(missing: tuple[str, ...] = tuple(n for n, _, _ in AGENT_NEEDS)) -> str:
    """How to set the parts of `aip agent`'s model named in `missing` (all three by default)."""
    needs = [n for n in AGENT_NEEDS if n[0] in missing]
    return f"`aip config agent {' '.join(flag for _, flag, _ in needs)}`, or {_listed([env for _, _, env in needs])}"


AGENT_HINT = agent_hint()
CONFIGURE_HINT = "run `aip config server local` to record runs on this machine, or `aip config server URL` for a server elsewhere"
LOCAL, NONE = "local", "none"


def config_path() -> Path:
    override = os.environ.get(CONFIG_ENV)
    return Path(override) if override else Path.home() / ".config" / "aip" / "config.json"


def load_config() -> JSON:
    path = config_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_config(config: JSON) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)  # it may hold the token and the key
    except OSError:
        pass
    return path


@dataclass(frozen=True)
class Settings:
    """What a `Client()` with no arguments uses. `token_set` and `decision_model_key_set`, not
    the secrets, so printing it leaks nothing; `decision_model_key` is for the resolver."""
    server: str | None                 # the URL; the local server's own when `local`
    source: str | None                 # where the server came from: the variable or the file
    token: str | None
    decision_model_url: str | None     # the endpoint as configured; None means TypeSafe's (`DEFAULT_URL`)
    decision_model_key: str | None
    decision_model_source: str | None  # where the model came from: the variable(s) or the file
    batch: int
    path: Path
    local: bool = False                # the server is this machine's, started on demand (`aip config server local`)
    agent_model_uri: str | None = None   # `aip agent`'s chat endpoint; there is no default
    agent_model_key: str | None = None
    agent_model_name: str | None = None  # the model to ask it for; no default either
    agent_source: str | None = None
    script_timeout: float | None = 300.0  # seconds one script may run, wherever a script runs; None: no cap
    signed_in: bool = False              # a pass from `aip login` is kept for this server
    user: str | None = None              # and whose it is, as the pass names them
    service_account: str | None = None   # `AIP_CLIENT_ID`, when it and `AIP_CLIENT_SECRET` are set

    @property
    def token_set(self) -> bool:
        return bool(self.token)

    @property
    def decision_model_key_set(self) -> bool:
        return bool(self.decision_model_key)

    @property
    def decision_model_configured(self) -> bool:
        """A model is configured when an endpoint or a key is set (plan R4)."""
        return bool(self.decision_model_url or self.decision_model_key)

    @property
    def decision_model_endpoint(self) -> str:
        """The URL the resolver speaks to: the configured one, else TypeSafe's."""
        return self.decision_model_url or DEFAULT_URL

    @property
    def decision_model(self) -> str:
        """The `aip config` line: the endpoint and whether a key is set, never the key."""
        if not self.decision_model_configured:
            return f"decision model: none (a Decide fails the run with no_decision_model; {DECISION_MODEL_HINT})"
        where = f"{self.decision_model_endpoint}" + ("  (TypeSafe's, the default)" if not self.decision_model_url else "")
        key = "set" if self.decision_model_key_set else "none"
        return f"decision model: {where}  key: {key}  (from {self.decision_model_source})"

    @property
    def agent_configured(self) -> bool:
        """`aip agent` can run when its endpoint, its model's name and its key are all set: none has a default."""
        return not self.agent_missing

    @property
    def agent_missing(self) -> tuple[str, ...]:
        """Which of `aip agent`'s three are not set, as `aip config` names them."""
        have = {"model uri": self.agent_model_uri, "model name": self.agent_model_name, "model key": self.agent_model_key}
        return tuple(name for name, value in have.items() if not value)

    @property
    def agent_unset(self) -> str | None:
        """What is missing and how to set it, the words a refusal and `aip config` share; None when nothing is."""
        missing = self.agent_missing
        if not missing:
            return None
        return f"its {_listed(list(missing))} {'is' if len(missing) == 1 else 'are'} not set: {agent_hint(missing)}"

    @property
    def agent_model_endpoint(self) -> str | None:
        return self.agent_model_uri

    @property
    def agent_model(self) -> str | None:
        return self.agent_model_name

    @property
    def agent(self) -> str:
        """The `aip config` block for `aip agent`: endpoint, model, whether a key is set, and what is missing."""
        source = f"  (from {self.agent_source})" if self.agent_source else ""
        unset = f"\n  `aip agent` refuses to start: {self.agent_unset}" if self.agent_unset else ""
        return (f"agent:{source}\n  model uri:   {self.agent_model_uri or NONE}\n  model name:  {self.agent_model_name or NONE}\n"
                f"  model key:   {'set' if self.agent_model_key else NONE}{unset}")

    @property
    def sign_in(self) -> str | None:
        """The `aip config` line for who is signed in to the server, never the pass; None when
        nobody is."""
        if self.service_account:
            return (f"signed in: as the service account {self.service_account} ({CLIENT_ID_ENV}, {CLIENT_SECRET_ENV}), where the "
                    "server uses an identity provider")
        if self.signed_in:
            return f"signed in: {self.user or 'yes'}  (`aip logout` signs out)"
        return None

    @property
    def script_cap(self) -> str:
        """The `aip config` line for the script cap."""
        seconds = "none" if self.script_timeout is None else f"{self.script_timeout:g} seconds"
        return f"script timeout: {seconds} per script"


def settings() -> Settings:
    config = load_config()
    server = os.environ.get(SERVER_ENV) or config.get("server") or None
    source = SERVER_ENV if os.environ.get(SERVER_ENV) else (str(config_path()) if config.get("server") else None)
    local = isinstance(server, str) and server.strip().lower() == LOCAL
    if local:
        from aip.client.local import url as local_url

        server = local_url()
    elif isinstance(server, str) and server.strip().lower() == NONE:
        server = None
    token = os.environ.get(TOKEN_ENV) or config.get("token") or None
    model = config.get("decision_model") if isinstance(config.get("decision_model"), dict) else {}
    # A variable that is set wins over the file even when it is empty: `AIP_DECISION_MODEL_KEY=` is "no key".
    url = (os.environ[DECISION_MODEL_ENV] if DECISION_MODEL_ENV in os.environ else model.get("url")) or None
    key = (os.environ[DECISION_MODEL_KEY_ENV] if DECISION_MODEL_KEY_ENV in os.environ else model.get("api_key")) or None
    from_env = [v for v in (DECISION_MODEL_ENV, DECISION_MODEL_KEY_ENV) if os.environ.get(v)]
    model_source = ", ".join(from_env) if from_env else (str(config_path()) if url or key else None)
    batch = _int(os.environ.get(BATCH_ENV)) or _int(config.get("batch")) or DEFAULT_BATCH
    block = _agent_block(config)
    values = {}
    for field, env in (("model_uri", AGENT_MODEL_URI_ENV), ("model_key", AGENT_MODEL_KEY_ENV), ("model_name", AGENT_MODEL_NAME_ENV)):
        values[field] = (os.environ[env] if env in os.environ else block.get(field)) or None
    agent_env = [v for v in (AGENT_MODEL_URI_ENV, AGENT_MODEL_NAME_ENV, AGENT_MODEL_KEY_ENV) if os.environ.get(v)]
    agent_source = ", ".join(agent_env) if agent_env else (str(config_path()) if any(values.values()) else None)
    uri = values["model_uri"]
    from aip.model.environment import script_timeout

    server = server.rstrip("/") if server else None
    kept = _sign_ins(config).get(server) if server else None
    service = os.environ.get(CLIENT_ID_ENV) if os.environ.get(CLIENT_ID_ENV) and os.environ.get(CLIENT_SECRET_ENV) else None
    return Settings(server, source, token, url.rstrip("/") if url else None, key, model_source,
                    batch, config_path(), local, uri.rstrip("/") if uri else None, values["model_key"], values["model_name"],
                    agent_source, script_timeout(config.get("script_timeout")), kept is not None,
                    (kept or {}).get("user") or None, service)


def _sign_ins(config: JSON) -> JSON:
    """The file's `sign_in` block: one entry per server address."""
    block = config.get(SIGN_IN)
    return {k: v for k, v in block.items() if isinstance(v, dict) and v.get("pass")} if isinstance(block, dict) else {}


def sign_in(server: str) -> JSON | None:
    """What is kept of the sign-in to the server at this address, or None."""
    return _sign_ins(load_config()).get(server.rstrip("/"))


def save_sign_in(server: str, kept: JSON) -> None:
    """Keep a sign-in under its server's address, in place of any earlier one."""
    config = load_config()
    config[SIGN_IN] = {**_sign_ins(config), server.rstrip("/"): kept}
    save_config(config)


def forget_sign_in(server: str) -> bool:
    """Forget the pass and its renewal token for this server; False when there was none."""
    config = load_config()
    kept = _sign_ins(config)
    if kept.pop(server.rstrip("/"), None) is None:
        return False
    if kept:
        config[SIGN_IN] = kept
    else:
        config.pop(SIGN_IN, None)
    save_config(config)
    return True


AGENT_FIELDS = ("model_uri", "model_name", "model_key")


def _agent_block(config: JSON) -> JSON:
    """The file's `agent` block."""
    block = config.get("agent")
    return {k: v for k, v in block.items() if k in AGENT_FIELDS} if isinstance(block, dict) else {}


def _int(value: Any) -> int | None:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n >= 1 else None


def configure(server: str | None = None, token: str | None = None, decision_model: str | None = None,
              decision_model_key: str | None = None, batch: int | None = None, clear: bool = False, *,
              script_timeout: float | str | None = None) -> Settings:
    """Write the config file: arguments left None are unchanged, an empty string forgets the
    value, `clear` forgets everything. `server` is a URL, `local` for this machine's server
    started on demand, or `none` (the same as an empty string). `decision_model` is the
    endpoint's URL, `decision_model_key` its key. `script_timeout` is the seconds one script
    may run (`0` or `none`: no cap; an empty string forgets it, back to 300). `aip agent`'s block
    is written by `configure_agent`."""
    if clear:
        save_config({})
        return settings()
    config = load_config()
    if server is not None and server.strip().lower() in (LOCAL, NONE):
        server = LOCAL if server.strip().lower() == LOCAL else ""
    for key, value in (("server", server.rstrip("/") if server else server), ("token", token)):
        if value:
            config[key] = value
        elif value is not None:
            config.pop(key, None)
    model = dict(config.get("decision_model") or {}) if isinstance(config.get("decision_model"), dict) else {}
    for key, value in (("url", decision_model.rstrip("/") if decision_model else decision_model), ("api_key", decision_model_key)):
        if value:
            model[key] = value
        elif value is not None:
            model.pop(key, None)
    if model:
        config["decision_model"] = model
    else:
        config.pop("decision_model", None)
    if script_timeout is not None:
        if str(script_timeout).strip() == "":
            config.pop("script_timeout", None)
        else:
            from aip.model.environment import parse_script_timeout

            seconds = parse_script_timeout(script_timeout, "--script-timeout")
            config["script_timeout"] = 0 if seconds is None else seconds
    if batch is not None:
        if batch < 1:
            raise ValueError(f"the batch size is at least 1, not {batch}")
        config["batch"] = batch
    save_config(config)
    return settings()


def configure_agent(model_uri: str | None = None, model_name: str | None = None, model_key: str | None = None) -> Settings:
    """Write `aip agent`'s block (`aip config agent`): arguments left None are unchanged, an
    empty string forgets the value (back to its default; for the key, no key)."""
    config = load_config()
    block = _agent_block(config)
    for key, value in (("model_uri", model_uri.rstrip("/") if model_uri else model_uri), ("model_name", model_name),
                       ("model_key", model_key)):
        if value:
            block[key] = value
        elif value is not None:
            block.pop(key, None)
    if block:
        config["agent"] = block
    else:
        config.pop("agent", None)
    save_config(config)
    return settings()


def identity(agent: str | None = None, session: str | None = None, default_agent: str | None = None,
             agent_version: str | None = None) -> JSON:
    """Who runs: `agent` from the argument, `AIP_AGENT` or the caller's default; `session` from
    the argument or `AIP_SESSION`; `user` left for the server to fill from the token;
    `agent_version` only when the caller gives one."""
    who = {"agent": agent or os.environ.get(AGENT_ENV) or default_agent, "session": session or os.environ.get(SESSION_ENV) or None,
           "user": None}
    if agent_version:
        who["agent_version"] = agent_version
    return who


__all__ = ["CONFIG_ENV", "SERVER_ENV", "TOKEN_ENV", "BATCH_ENV", "AGENT_ENV", "SESSION_ENV", "DECISION_MODEL_ENV", "LOCAL", "NONE",
           "DECISION_MODEL_KEY_ENV", "CONFIGURE_HINT", "AGENT_MODEL_URI_ENV", "AGENT_MODEL_NAME_ENV", "AGENT_MODEL_KEY_ENV",
           "AGENT_HINT", "AGENT_NEEDS", "agent_hint", "DECISION_MODEL_HINT", "Settings", "config_path",
           "load_config", "save_config", "settings", "configure", "configure_agent", "identity", "CLIENT_ID_ENV", "CLIENT_SECRET_ENV",
           "sign_in", "save_sign_in", "forget_sign_in"]

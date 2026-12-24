"""How `aip server` is configured: a TOML file, a `.env` file, the environment, and flags.

Precedence, highest first:

1. command-line flags (`aip server --port 9000`)
2. the environment, including a `.env` file loaded into it (`load_env_file`; a variable
   already set in the real environment is never overridden by the file)
3. the config file (`aip-server.toml`; `read_config` parses it, `apply_config` turns it
   into flag defaults and fills in unset environment variables)
4. built-in defaults

The config file has four tables. `[server]` is the listener: `host`, `port`, `token`,
`read_token`, `localhost_open`, `log_level`, `allow_origins` (pages on these origins may call
the server; loopback origins always may, for the console). `[tokens]` names people: each line
is `name = "token"`, a bearer token with every scope whose runs are recorded with that name as
their `user`. `[backend]` picks the store: `kind` (`relate`, the default, or `neo4j`), `path`
for the Relate store file, `uri`, `user`, `password`, `database` for Neo4j. `[access]` hands identity to an identity provider in place
of the tokens (`aip.server.access`): `issuer`, its address; `audience`, what a pass must be issued
for, required with `issuer`; `client_id`, the application `aip login` signs in as when that is not
the audience; `roles_claim`, where the pass holds the roles (`roles` unless set, a dotted path);
and the table `[access.roles]`, the provider's role names onto AIP's. A server uses tokens or an
identity provider, never both: a file with `issuer` and any of `token`, `read_token` or `[tokens]`
is refused. The Neo4j values
are applied by setting their `NEO4J_*` environment variables when unset, since the Neo4j
connection reads those; that is what makes rule 2 beat rule 3 for them too. The filesystem
backend of 0.8 is gone: `kind = "filesystem"` is refused with where the store is now, and its
`root` and `cache_dir` are ignored with a warning. The server holds no decision-model key: every run is local to its client, which calls the
model (`aip config --decision-model`), so a `[decision_model]` table is refused with that
instruction. The server serves no UI either, so `server.inspector` is ignored
with a warning that points to the console (`npx aip-console`).

The file is looked up as `--config FILE`, then `$AIP_SERVER_CONFIG`, then `./aip-server.toml`,
then the per-user `~/.config/aip/server.toml` (`user_config_path`, beside the client's
`config.json`). `aip server --init` writes the complete commented `EXAMPLE` there, which is
how an installed user, with no repo, configures the server: run `--init`, edit the file it
names, run `aip server`. `--example-config` prints the same text.
"""

from __future__ import annotations

import os
import sys
import tomllib
from pathlib import Path
from typing import Any, Dict

JSON = Dict[str, Any]

CONFIG_FILE = "aip-server.toml"
CONFIG_ENV = "AIP_SERVER_CONFIG"
ENV_FILE = ".env"
USER_CONFIG_NAME = "server.toml"
DEFAULT_STORE = Path("~/.local/share/aip/server/store.rl")   # the Relate backend's one file

# config key -> (environment variable, ) for the values the libraries read from the environment
_ENV_KEYS = {
    ("backend", "uri"): "NEO4J_URI",
    ("backend", "user"): "NEO4J_USERNAME",
    ("backend", "password"): "NEO4J_PASSWORD",
    ("backend", "database"): "NEO4J_DATABASE",
}

# config key -> argparse destination, for the values only flags carry
_FLAG_KEYS = {
    ("server", "host"): "host",
    ("server", "port"): "port",
    ("server", "token"): "token",
    ("server", "read_token"): "read_token",
    ("server", "log_level"): "log_level",
    ("server", "allow_origins"): "allow_origin",
    ("backend", "kind"): "backend",
    ("backend", "path"): "path",
}

_KNOWN = {
    "server": {"host", "port", "token", "read_token", "localhost_open", "log_level", "allow_origins"},
    "backend": {"kind", "path", "uri", "user", "password", "database"},
    "access": {"issuer", "audience", "client_id", "roles_claim", "roles"},
}

EXAMPLE = """\
# aip server configuration. `aip server` reads this from ~/.config/aip/server.toml
# (`aip server --init` writes it there), from ./aip-server.toml, or from `--config FILE`.
# Flags override the environment, the environment overrides this file.

[server]
host = "127.0.0.1"        # keep on localhost unless `token` is set: publishing runs code here
port = 8000
# token = "..."           # bearer token for everything; `read_token` grants read only
# read_token = "..."
localhost_open = true     # loopback clients need no token
log_level = "info"
# allow_origins = ["https://console.example.com"]   # web pages that may call this server;
#                           # loopback origins (the console on this machine) always may

# [tokens]                # one bearer token per person: the name is the `user` of their runs
# zach = "..."

# [access]                # an identity provider in place of the tokens above: never both
# issuer = "https://id.example.com/realms/acme"   # its address, as its passes name it
# audience = "aip"         # what a pass must be issued for; required with `issuer`
# client_id = "aip"        # the application `aip login` signs in as; the audience unless set
# roles_claim = "roles"    # where the pass holds the roles, a dotted path
#                          # (Keycloak: "resource_access.aip.roles"; Okta: "groups")
# [access.roles]           # the provider's role names onto AIP's, when it cannot hold `:` or `*`
# "aip-run-lending" = "aip:run:lending_*"

[backend]
kind = "relate"           # one file this server alone writes; or "neo4j" for a shared database
path = "~/.local/share/aip/server/store.rl"   # relate: the store file
# uri = "neo4j://localhost:7687"   # neo4j: or NEO4J_URI; also a Relate store served with
#                                  # `relate serve --bolt PORT`, to share it with a Browser
# user = "neo4j"                   # or NEO4J_USERNAME
# password = "..."                 # or NEO4J_PASSWORD
# database = "neo4j"               # or NEO4J_DATABASE

# No decision model here: every run is local to its client, which calls the model itself
# (`aip config --decision-model URL --decision-model-key KEY` on the client).
"""


# Keys an older `aip` wrote into this file that change nothing now. A file that still holds one
# is read with a warning: refusing it kept a server from starting over a line that does no harm.
# `backend.kind = "filesystem"` is not here, since ignoring it would quietly move the store.
RETIRED = {
    ("server", "inspector"): "the server serves no UI since 0.6a0; the console is `npx aip-console --server URL`",
    ("backend", "root"): "the filesystem backend is gone since 0.9 and the store is one Relate file, `backend.path`",
    ("backend", "cache_dir"): "the server materialises nothing since 0.9",
}


class ConfigError(ValueError):
    """A config or env file that cannot be used, with the path and what is wrong."""


def user_config_path() -> Path:
    """`~/.config/aip/server.toml`: next to the client's `config.json` (so `AIP_CONFIG` moves both)."""
    from aip.client.config import config_path

    return config_path().parent / USER_CONFIG_NAME


def find_config(explicit: Path | None, environ: Dict[str, str] | None = None) -> Path | None:
    """The config file to use: `--config`, `$AIP_SERVER_CONFIG`, `./aip-server.toml`, the user file."""
    environ = os.environ if environ is None else environ
    if explicit is not None:
        return explicit
    if environ.get(CONFIG_ENV):
        return Path(environ[CONFIG_ENV])
    for candidate in (Path(CONFIG_FILE), user_config_path()):
        if candidate.is_file():
            return candidate
    return None


def write_example(path: Path) -> Path:
    """Write `EXAMPLE` to `path`, mode 0600 (it may come to hold keys). Refuses to overwrite."""
    if path.exists():
        raise ConfigError(f"{path} already exists; edit it, or remove it to start over")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(EXAMPLE, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return path


# ------------------------------------------------------------------------------ .env


def parse_env_file(text: str) -> Dict[str, str]:
    """`KEY=value` lines; blank lines and `#` comments skipped; an `export ` prefix and
    single or double quotes around the value are allowed. No interpolation."""
    values: Dict[str, str] = {}
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not key or not key.replace("_", "a").isalnum() or key[0].isdigit():
            raise ConfigError(f"line {lineno}: expected KEY=value, got {raw.strip()!r}")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value[:value.index(" #")].rstrip()
        values[key] = value
    return values


def load_env_file(path: Path, environ: Dict[str, str] | None = None) -> Dict[str, str]:
    """Set each variable in the file that is not already set. Returns what was applied."""
    environ = os.environ if environ is None else environ
    try:
        values = parse_env_file(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"{path}: {exc.strerror}") from exc
    except ConfigError as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    applied = {k: v for k, v in values.items() if k not in environ}
    environ.update(applied)
    return applied


# ----------------------------------------------------------------------------- config


def read_config(path: Path) -> JSON:
    """Parse and check the TOML: only the known tables and their keys."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"{path}: {exc.strerror}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    for table, values in data.items():
        if table == "decision_model":
            raise ConfigError(f"{path}: [decision_model] is not a server setting: every run is local to its client, "
                              "which calls the model itself; remove the table and run "
                              "`aip config --decision-model URL --decision-model-key KEY` on each client")
        if table == "tokens":
            if not isinstance(values, dict) or not all(isinstance(v, str) and v for v in values.values()):
                raise ConfigError(f"{path}: [tokens] is one `name = \"token\"` line per person")
            continue
        if table not in _KNOWN:
            raise ConfigError(f"{path}: unknown table [{table}]; expected one of {sorted([*_KNOWN, 'tokens'])}")
        if not isinstance(values, dict):
            raise ConfigError(f"{path}: [{table}] must be a table")
        for key in values:
            if (table, key) in RETIRED:
                print(f"aip server: warning: {path}: {table}.{key} is ignored: {RETIRED[table, key]}; remove the key",
                      file=sys.stderr)
                continue
            if key not in _KNOWN[table]:
                raise ConfigError(f"{path}: unknown key {table}.{key}; expected one of {sorted(_KNOWN[table])}")
    kind = data.get("backend", {}).get("kind")
    if kind == "filesystem":
        raise ConfigError(f"{path}: backend.kind \"filesystem\" is gone since 0.9: the default store is one Relate file "
                          f"(kind \"relate\", `path` default {DEFAULT_STORE}); publish your procedures to it again with `aip publish`")
    if kind is not None and kind not in ("relate", "neo4j"):
        raise ConfigError(f"{path}: backend.kind must be \"relate\" or \"neo4j\", not {kind!r}")
    check_access(path, data)
    return {table: {k: v for k, v in values.items() if (table, k) not in RETIRED} if table in _KNOWN else values
            for table, values in data.items()}


def check_access(path: Path, data: JSON) -> None:
    """`[access]`: an issuer and an audience, the roles map as text onto text, and no token beside it."""
    from aip.server.access import CHOOSE_ONE

    access = data.get("access")
    if access is None:
        return
    for key in ("issuer", "audience", "client_id", "roles_claim"):
        if key in access and not (isinstance(access[key], str) and access[key].strip()):
            raise ConfigError(f"{path}: access.{key} must be text")
    issuer = access.get("issuer")
    if not issuer:
        raise ConfigError(f"{path}: [access] needs `issuer`, the identity provider's address; remove the table to use tokens or none")
    if not issuer.startswith(("https://", "http://")):
        raise ConfigError(f"{path}: access.issuer is the identity provider's address (https://...), not {issuer!r}")
    if not access.get("audience"):
        raise ConfigError(f"{path}: access.audience is required with `issuer`: what a pass must be issued for, "
                          "so that a pass for another application is refused")
    roles = access.get("roles", {})
    if not isinstance(roles, dict) or not all(isinstance(v, str) and v for v in roles.values()):
        raise ConfigError(f"{path}: [access.roles] is one `\"the provider's name\" = \"aip:run:lending_*\"` line per role")
    server = data.get("server", {})
    if server.get("token") or server.get("read_token") or data.get("tokens"):
        raise ConfigError(f"{path}: {CHOOSE_ONE}")


def apply_config(config: JSON, environ: Dict[str, str] | None = None) -> JSON:
    """Flag defaults from the file (`{dest: value}`), and the `NEO4J_*` variables set where the
    environment does not already have them."""
    environ = os.environ if environ is None else environ
    defaults: JSON = {}
    for (table, key), var in _ENV_KEYS.items():
        value = config.get(table, {}).get(key)
        if value is not None and var not in environ:
            environ[var] = str(value)
    for (table, key), dest in _FLAG_KEYS.items():
        value = config.get(table, {}).get(key)
        if value is None:
            continue
        if dest == "path":
            value = Path(str(value)).expanduser()
        if dest == "allow_origin":
            if not isinstance(value, list) or not all(isinstance(o, str) for o in value):
                raise ConfigError("server.allow_origins must be a list of origins, like [\"https://console.example.com\"]")
        defaults[dest] = value
    localhost_open = config.get("server", {}).get("localhost_open")
    if localhost_open is not None:
        defaults["no_localhost"] = not bool(localhost_open)
    if config.get("tokens"):
        defaults["named_tokens"] = dict(config["tokens"])
    if config.get("access"):
        from aip.server.access import ROLES_CLAIM, Access

        access = config["access"]
        defaults["access"] = Access(issuer=access["issuer"], audience=access["audience"], client_id=access.get("client_id"),
                                    roles_claim=access.get("roles_claim", ROLES_CLAIM), roles=dict(access.get("roles", {})))
    return defaults


__all__ = ["CONFIG_ENV", "CONFIG_FILE", "ENV_FILE", "EXAMPLE", "ConfigError", "apply_config",
           "DEFAULT_STORE", "find_config", "load_env_file", "parse_env_file", "read_config", "user_config_path", "write_example"]

"""Who may use the MCP server (`/mcp`, web/mcp/) and from where.

Each MCP client (Claude Desktop, LM Studio, Open WebUI…) gets its own token, created in Configuración → «Integración
MCP» with a name and a scope. Only the token's SHA-256 is stored, like the session tokens and the widget key: it is
256 random bits, so a slow hash adds nothing, and neither the database nor a backup can give it back. It is shown
whole once, when created. Revoking deletes the row; changing the admin password revokes them all
(`web/services/auth_service.update_password`).

Scopes: `read` only reads. `process` also starts the syncs that already exist as buttons (library, requests,
catalog, «Tus subidas»), with their own throttles. No scope can
ever upload, delete or change settings.

The whole feature is off until `mcp.enabled` is on. `/mcp` only answers requests whose Host is in the allowlist:
localhost by default, plus `mcp.allowed_hosts` and the `EMUWARR_MCP_ALLOWED_HOSTS` variable (comma-separated), for a
LAN address or a reverse proxy's name.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
from typing import Optional
from urllib.parse import urlsplit

from .settings import get_setting_canonical, set_setting

ENABLED_SETTING = "mcp.enabled"
ALLOWED_HOSTS_SETTING = "mcp.allowed_hosts"
ALLOWED_HOSTS_ENV = "EMUWARR_MCP_ALLOWED_HOSTS"

READ = "read"
PROCESS = "process"
# What each scope allows: `process` includes `read`.
SCOPE_GRANTS: dict[str, frozenset[str]] = {
    READ: frozenset({READ}),
    PROCESS: frozenset({READ, PROCESS}),
}
# The scopes a new token can get today.
CREATABLE_SCOPES: tuple[str, ...] = (READ, PROCESS)

LOCAL_HOSTS: tuple[str, ...] = ("localhost", "127.0.0.1", "[::1]")
NAME_MAX = 60
_PREFIX = "emwmcp_"
_MAX_CANDIDATE = 200
# last_used_at is written at most once a minute per token: a chatty client shouldn't write the DB on every call.
_USE_WRITE_SECONDS = 60


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# On/off and hosts
# ---------------------------------------------------------------------------

# The last value read or written in this process: lets /mcp turn a throttled address away without opening the DB.
_last_known_enabled = False
_enabled_lock = threading.Lock()
_enabled_generation = 0  # bumped by every set_enabled, so a read that began before it can't overwrite it


def is_enabled(conn: sqlite3.Connection) -> bool:
    global _last_known_enabled
    with _enabled_lock:
        generation = _enabled_generation
    value = (get_setting_canonical(conn, ENABLED_SETTING) or "").strip().lower() in ("1", "true", "yes", "on")
    with _enabled_lock:
        if generation == _enabled_generation:
            _last_known_enabled = value
    return value


def last_known_enabled() -> bool:
    """`is_enabled` as this process last saw it (each /mcp request and each switch change refresh it)."""
    with _enabled_lock:
        return _last_known_enabled


def set_enabled(conn: sqlite3.Connection, enabled: bool) -> None:
    """Commits, then updates the in-memory hint: a read that started before the commit can't put back the old value."""
    global _last_known_enabled, _enabled_generation
    set_setting(conn, ENABLED_SETTING, "true" if enabled else "false")
    conn.commit()
    with _enabled_lock:
        _enabled_generation += 1
        _last_known_enabled = enabled


def normalize_host(value: str) -> Optional[str]:
    """`host` or `host:port`, lowercase, from what the user typed (a pasted URL works too). None if it isn't one."""
    text = (value or "").strip().lower()
    if not text:
        return None
    if "://" not in text:
        text = "//" + text
    try:
        parts = urlsplit(text)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    if not host or any(c in host for c in " /\\@?#"):
        return None
    if ":" in host:  # IPv6
        host = f"[{host}]"
    return f"{host}:{port}" if port else host


def _parse_hosts(text: Optional[str]) -> list[str]:
    hosts: list[str] = []
    for part in (text or "").replace(";", ",").replace("\n", ",").split(","):
        host = normalize_host(part)
        if host and host not in hosts:
            hosts.append(host)
    return hosts


def saved_hosts(conn: sqlite3.Connection) -> list[str]:
    """The hosts added in Configuración (without localhost and the environment's)."""
    return _parse_hosts(get_setting_canonical(conn, ALLOWED_HOSTS_SETTING))


def env_hosts() -> list[str]:
    return _parse_hosts(os.environ.get(ALLOWED_HOSTS_ENV))


def set_saved_hosts(conn: sqlite3.Connection, hosts: list[str]) -> list[str]:
    """Saves the valid ones and returns them. NO confirma."""
    clean = _parse_hosts(",".join(hosts))
    set_setting(conn, ALLOWED_HOSTS_SETTING, ",".join(clean))
    return clean


def allowed_hosts(conn: sqlite3.Connection) -> list[str]:
    hosts = list(LOCAL_HOSTS)
    for host in env_hosts() + saved_hosts(conn):
        if host not in hosts:
            hosts.append(host)
    return hosts


def host_allowed(host_header: Optional[str], allowed: list[str]) -> bool:
    """Whether a request's Host (or an Origin's host) is in the list. An entry without a port takes any port."""
    host = normalize_host(host_header or "")
    if not host:
        return False
    bare = host.rsplit(":", 1)[0] if not host.endswith("]") else host
    return host in allowed or bare in allowed


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------

class InvalidToken(ValueError):
    """A token that can't be created; `field` says which part was wrong ("name" or "scope")."""

    def __init__(self, field: str) -> None:
        super().__init__(field)
        self.field = field


def create_token(conn: sqlite3.Connection, name: str, scope: str) -> tuple[int, str]:
    """A new token. Returns its id and the token in clear: the only time it exists outside the client. NO confirma:
    call remember_hashes once committed. InvalidToken with a bad name or scope."""
    name = " ".join((name or "").split())
    if not name or len(name) > NAME_MAX:
        raise InvalidToken("name")
    if scope not in CREATABLE_SCOPES:
        raise InvalidToken("scope")
    token = _PREFIX + secrets.token_urlsafe(32)
    cur = conn.execute(
        "INSERT INTO mcp_tokens (name, scope, token_hash) VALUES (?, ?, ?)", (name, scope, _hash(token)))
    return int(cur.lastrowid), token


def list_tokens(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT id, name, scope, created_at, last_used_at FROM mcp_tokens ORDER BY id").fetchall()
    return [dict(r) for r in rows]


def revoke(conn: sqlite3.Connection, token_id: int) -> bool:
    """NO confirma."""
    return conn.execute("DELETE FROM mcp_tokens WHERE id = ?", (token_id,)).rowcount > 0


def revoke_all(conn: sqlite3.Connection) -> int:
    """NO confirma."""
    return conn.execute("DELETE FROM mcp_tokens").rowcount


def find(conn: sqlite3.Connection, candidate: Optional[str]) -> Optional[dict]:
    """The token row for `candidate` (id, name, scope, last_used_at), or None. Looked up by its SHA-256 through the
    unique index (the digest of a guess tells nothing about a real token's), then compared in constant time."""
    if not candidate or not candidate.startswith(_PREFIX) or len(candidate) > _MAX_CANDIDATE:
        return None
    digest = _hash(candidate)
    found = conn.execute("SELECT id, name, scope, token_hash, last_used_at FROM mcp_tokens WHERE token_hash = ?",
                         (digest,)).fetchone()
    if found is None or not hmac.compare_digest(found["token_hash"], digest):
        return None
    return {"id": found["id"], "name": found["name"], "scope": found["scope"], "last_used_at": found["last_used_at"]}


# The digests of the tokens as last read in this process: lets /mcp tell a real token from a wrong one while an address
# is held off, without opening the DB. Only a hint: whatever it lets through is still checked by `find`.
_known_hashes: set[str] = set()
_hashes_lock = threading.Lock()


def remember_hashes(conn: sqlite3.Connection) -> None:
    """Refreshes the hint. Called on each bad token, so it is fresh by the time an address is held off, and once a new
    token is committed; a revoked one goes at its next use. Read and kept in one go: a read from before a new token's
    commit can't overwrite a later one."""
    global _known_hashes
    with _hashes_lock:
        _known_hashes = {row[0] for row in conn.execute("SELECT token_hash FROM mcp_tokens")}


def may_be_valid(candidate: Optional[str]) -> bool:
    """Whether `candidate` was a token's value the last time this process read them, without the DB."""
    return bool(candidate) and len(candidate) <= _MAX_CANDIDATE and _hash(candidate) in _known_hashes


def record_use(conn: sqlite3.Connection, token: dict) -> None:
    """Stamps last_used_at, at most once a minute. NO confirma."""
    conn.execute(
        "UPDATE mcp_tokens SET last_used_at = CURRENT_TIMESTAMP WHERE id = ? AND (last_used_at IS NULL OR "
        "last_used_at < datetime('now', ?))",
        (token["id"], f"-{_USE_WRITE_SECONDS} seconds"),
    )


def grants(scope: str) -> frozenset[str]:
    return SCOPE_GRANTS.get(scope, frozenset())


def stored_secrets(conn: sqlite3.Connection) -> list[str]:
    """Every credential the install keeps (secret settings, the Radarr/Sonarr API keys), longest first, so an MCP
    answer can be scrubbed of them by value wherever they hide."""
    from .settings import all_settings, es_secreto
    values = {v.strip() for k, v in all_settings(conn, strict=True).items() if v and es_secreto(k)}
    values |= {r[0].strip() for r in conn.execute("SELECT api_key FROM instances WHERE api_key IS NOT NULL")}
    # Same minimum as tapar_claves, which skips anything shorter.
    return sorted((v for v in values if len(v) >= 4), key=len, reverse=True)

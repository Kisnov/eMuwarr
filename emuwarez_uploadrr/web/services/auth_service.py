"""User and session management for local authentication."""
from __future__ import annotations

import logging
import math
import sqlite3
import threading
import time
from typing import Optional

from ..security import (
    DUMMY_PASSWORD_HASH, create_token, hash_password, hash_token, needs_rehash, pad_failed_verify, verify_password,
)

logger = logging.getLogger(__name__)

# Una sesión caduca a los 30 días sin usarse y, usándose, a los 90 de abrirse.
SESSION_IDLE_DAYS = 30
SESSION_MAX_DAYS = 90
_SESSION_ALIVE = (
    "s.revoked_at IS NULL"
    f" AND s.created_at > datetime('now', '-{SESSION_MAX_DAYS} days')"
    f" AND COALESCE(s.last_used_at, s.created_at) > datetime('now', '-{SESSION_IDLE_DAYS} days')"
)
# El uso se apunta como mucho cada 10 minutos: escribir en cada petición haría esperar a todas
# mientras una sincronización tiene la base ocupada.
_RECORD_EVERY_SECONDS = 600
_recorded: dict[str, float] = {}

# Tras 5 contraseñas falsas seguidas de la misma IP con el mismo usuario, 15 minutos sin poder probar; y tras 30
# de esa IP con cualquier usuario, también: así una IP solo crea un número acotado de claves en la tabla.
# En memoria: el servidor es un solo proceso.
MAX_FAILURES = 5
MAX_IP_FAILURES = 30
LOCKOUT_SECONDS = 15 * 60
_MAX_KEYS = 1000
_PRUNE_EVERY_SECONDS = 60
_USERNAME_MAX_LEN = 128
_failures: dict[tuple[str, Optional[str]], tuple[int, float]] = {}
# The same limit for the current password a signed-in user types to change their credentials, by session (the hash of
# its token) and from any IP: whoever holds a stolen session must not get unlimited guesses at it, nor lock the owner's
# own sessions out of changing it. Pruned like _failures.
_password_check_failures: dict[str, tuple[int, float]] = {}
_last_password_check_prune = float("-inf")
_last_prune = float("-inf")
_lock = threading.Lock()


class AuthError(Exception):
    """Raised when an auth operation fails (wrong creds, inactive user, etc.)."""


class CredentialsChanged(AuthError):
    """The password checked for this change was replaced before the change was written."""


def _keys(ip: Optional[str], login_name: str) -> list[tuple[tuple[str, Optional[str]], int]]:
    """Las dos cuentas de un intento, con su máximo: la de esa IP con ese usuario y la de esa IP con cualquiera."""
    ip = ip or ""
    return [((ip, login_name.strip().casefold()[:_USERNAME_MAX_LEN]), MAX_FAILURES), ((ip, None), MAX_IP_FAILURES)]


def _lockout_wait(ip: Optional[str], login_name: str, now: float) -> int:
    """Seconds left of the lockout; 1 when only the attempts in flight fill the limit. Call it holding `_lock`."""
    waits = [0]
    for key, max_failures in _keys(ip, login_name):
        failures, last = _failures.get(key, (0, now))
        remaining = LOCKOUT_SECONDS - (now - last)
        if failures >= max_failures and remaining > 0:
            waits.append(math.ceil(remaining))
        elif (failures if remaining > 0 else 0) + _attempts_in_flight.get(key, 0) >= max_failures:
            waits.append(1)
    return max(waits)


def lockout_seconds(ip: Optional[str], login_name: str) -> int:
    """Lo que falta para que esa IP pueda volver a probar con ese usuario; 0 si puede."""
    with _lock:
        return _lockout_wait(ip, login_name, time.monotonic())


# Login attempts whose password is being checked right now. They count towards the maximums, so parallel requests can't
# all pass the check before the first one fails; released when answered, so a correct login leaves nothing behind.
_attempts_in_flight: dict[tuple[str, Optional[str]], int] = {}


def reserve_login_attempt(ip: Optional[str], login_name: str) -> int:
    """Reserves one login attempt BEFORE its password is checked, in the same step that looks at the limits. Returns 0
    and the caller must `release_login_attempt` once it is answered; or the seconds to wait, and then nothing is
    reserved."""
    with _lock:
        wait = _lockout_wait(ip, login_name, time.monotonic())
        if not wait:
            for key, _ in _keys(ip, login_name):
                _attempts_in_flight[key] = _attempts_in_flight.get(key, 0) + 1
        return wait


def release_login_attempt(ip: Optional[str], login_name: str, *, failed: bool = False) -> None:
    """Ends a reserved attempt. A failed one becomes a recorded failure in the same step: never counted twice, nor
    missing in between."""
    with _lock:
        if failed:
            _count_failure(ip, login_name)
        for key, _ in _keys(ip, login_name):
            left = _attempts_in_flight.pop(key, 0) - 1
            if left > 0:
                _attempts_in_flight[key] = left


def _count_failure(ip: Optional[str], login_name: str) -> None:
    """Call it holding `_lock`."""
    global _last_prune
    now = time.monotonic()
    # Solo caducadas, y como mucho una vez por minuto: recorrer la tabla en cada fallo sería cuadrático.
    if len(_failures) > _MAX_KEYS and now - _last_prune >= _PRUNE_EVERY_SECONDS:
        _last_prune = now
        for key, (_, last) in list(_failures.items()):
            if now - last >= LOCKOUT_SECONDS:
                del _failures[key]
    for key, _ in _keys(ip, login_name):
        failures, last = _failures.get(key, (0, now))
        if now - last >= LOCKOUT_SECONDS:
            failures = 0  # consecutive failures, not lifetime ones
        _failures[key] = (failures + 1, now)


def forget_failures_older_than(ip: Optional[str], login_name: str, seconds: float) -> None:
    """Forget this IP's failure count for this user when its last failure is more than *seconds* old: they were
    against a password that has changed since (`web reset-password` runs in another process and cannot clear them).
    The IP-wide count stays: a password change must not let an IP that sprays many names resume early."""
    with _lock:
        now = time.monotonic()
        key = _keys(ip, login_name)[0][0]
        entry = _failures.get(key)
        if entry is not None and now - entry[1] > seconds:
            del _failures[key]


def seconds_since_password_change(conn: sqlite3.Connection, username: str) -> Optional[float]:
    """Seconds since the active user's password last changed (`update_password` stamps `updated_at`); None when
    there is no such user or the password is the one it was created with."""
    row = conn.execute(
        "SELECT (julianday('now') - julianday(updated_at)) * 86400 FROM users"
        " WHERE username = ? AND is_active = 1 AND updated_at > created_at",
        (username,),
    ).fetchone()
    return row[0] if row and row[0] is not None else None


def record_success(ip: Optional[str], login_name: str) -> None:
    with _lock:
        _failures.pop(_keys(ip, login_name)[0][0], None)


def reserve_password_check(session_key: str) -> int:
    """Counts one current-password attempt (change-credentials) for this session BEFORE it is checked, so parallel
    requests cannot get past the limit; a right password clears it (record_password_check_success). Returns what is
    left of a lockout, in seconds, without counting anything; 0 when the attempt may go ahead."""
    global _last_password_check_prune
    with _lock:
        now = time.monotonic()
        if len(_password_check_failures) > _MAX_KEYS and now - _last_password_check_prune >= _PRUNE_EVERY_SECONDS:
            _last_password_check_prune = now
            for key, (_, last) in list(_password_check_failures.items()):
                if now - last >= LOCKOUT_SECONDS:
                    del _password_check_failures[key]
        failures, last = _password_check_failures.get(session_key, (0, now))
        remaining = LOCKOUT_SECONDS - (now - last)
        if failures >= MAX_FAILURES and remaining > 0:
            return math.ceil(remaining)
        if now - last >= LOCKOUT_SECONDS:
            failures = 0  # consecutive failures, not lifetime ones
        _password_check_failures[session_key] = (failures + 1, now)
        return 0


def record_password_check_success(session_key: str) -> None:
    with _lock:
        _password_check_failures.pop(session_key, None)


def admin_exists(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM users WHERE role='admin' AND is_active=1"
    ).fetchone()
    return (row["n"] > 0) if row else False


def create_user(conn: sqlite3.Connection, username: str, password: str, role: str = "admin") -> int:
    """Insert a new user, return its id. Does NOT commit."""
    ph = hash_password(password)
    cur = conn.execute(
        """
        INSERT INTO users (username, password_hash, role, is_active)
        VALUES (?, ?, ?, 1)
        """,
        (username, ph, role),
    )
    return cur.lastrowid  # type: ignore[return-value]


def get_user_by_username(conn: sqlite3.Connection, username: str) -> Optional[dict]:
    row = conn.execute(
        "SELECT * FROM users WHERE username = ? AND is_active = 1",
        (username,),
    ).fetchone()
    return dict(row) if row else None


def authenticate(conn: sqlite3.Connection, username: str, password: str) -> dict:
    """Return user dict or raise AuthError. It leaves the write transaction open: a session created in it is only
    committed if the password verified here is still the user's, so a password changed meanwhile also ends this login."""
    user = get_user_by_username(conn, username)
    # An unknown user still pays for one PBKDF2 run: the response time must not tell whether the name exists.
    if not verify_password(password, user["password_hash"] if user else DUMMY_PASSWORD_HASH) or not user:
        if user:
            pad_failed_verify(user["password_hash"])  # an older, cheaper hash: as long as an unknown name
        raise AuthError("Credenciales incorrectas")
    old_hash = user["password_hash"]
    # Same password, stronger hash. Computed before any write, so the slow PBKDF2 run never holds the write lock.
    # Skipped while a restore runs: it compares the users before and after and would give up over this change.
    from ...services.backup_service import restore_running
    new_hash = None
    if needs_rehash(old_hash) and not restore_running():
        new_hash = hash_password(password)
    cur = conn.execute(
        "UPDATE users SET last_login_at = CURRENT_TIMESTAMP WHERE id = ? AND password_hash = ? AND is_active = 1",
        (user["id"], old_hash),
    )
    if not cur.rowcount:
        # Changed since it was read. Another login may only have made the hash stronger: then the password is the same.
        # The lock that UPDATE took is let go first: verifying is slow.
        conn.rollback()
        user, new_hash = get_user_by_username(conn, username), None
        if user is None or not verify_password(password, user["password_hash"]):
            raise AuthError("Credenciales incorrectas")
        cur = conn.execute(
            "UPDATE users SET last_login_at = CURRENT_TIMESTAMP WHERE id = ? AND password_hash = ? AND is_active = 1",
            (user["id"], user["password_hash"]),
        )
        if not cur.rowcount:
            raise AuthError("Credenciales incorrectas")
    # Asked again: a restore can start during the slow hash above, and it would give up over this change too.
    if new_hash and not restore_running():
        # Not a password change, so neither `updated_at` (it would clear lockouts, see seconds_since_password_change)
        # nor the sessions are touched; and only over the hash just verified, so a password changed meanwhile (another
        # tab, the CLI) is never undone.
        cur = conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ? AND password_hash = ?", (new_hash, user["id"], old_hash)
        )
        if cur.rowcount:
            user["password_hash"] = new_hash
    return user


def create_session(
    conn: sqlite3.Connection,
    user_id: int,
    user_agent: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> str:
    """Create an auth session, return the CLEAR token (not stored in DB)."""
    token = create_token()
    th = hash_token(token)
    conn.execute(
        """
        INSERT INTO auth_sessions (user_id, token_hash, user_agent, ip_address, last_used_at)
        VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
        """,
        (user_id, th, user_agent[:300] if user_agent else None, ip_address),
    )
    return token


def get_user_by_token(conn: sqlite3.Connection, token: str) -> Optional[dict]:
    """Resolve a clear token to the active user, or return None."""
    th = hash_token(token)
    row = conn.execute(
        f"""
        SELECT u.*,
               (s.last_used_at IS NULL OR s.last_used_at < datetime('now', '-10 minutes')) AS por_apuntar
        FROM auth_sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = ?
          AND {_SESSION_ALIVE}
          AND u.is_active = 1
        """,
        (th,),
    ).fetchone()
    if not row:
        return None
    user = dict(row)
    if user.pop("por_apuntar"):
        _record_use(conn, th)
    return user


def _record_use(conn: sqlite3.Connection, token_hash: str) -> None:
    """Apunta que la sesión se ha usado. Con la base ocupada se deja para la próxima: la petición no espera."""
    now = time.monotonic()
    if now - _recorded.get(token_hash, -_RECORD_EVERY_SECONDS) < _RECORD_EVERY_SECONDS:
        return
    _recorded[token_hash] = now
    wait = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    conn.execute("PRAGMA busy_timeout = 0")
    try:
        conn.execute("UPDATE auth_sessions SET last_used_at = CURRENT_TIMESTAMP WHERE token_hash = ?", (token_hash,))
    except sqlite3.OperationalError:
        logger.debug("No se pudo apuntar el uso de la sesión (base ocupada)", exc_info=True)
    finally:
        conn.execute(f"PRAGMA busy_timeout = {int(wait)}")


def list_sessions(conn: sqlite3.Connection, user_id: int, token: str) -> list[dict]:
    """Las sesiones abiertas del usuario, la más reciente primero; `current` marca la de *token*."""
    th = hash_token(token)
    rows = conn.execute(
        f"""
        SELECT s.id, s.token_hash, s.created_at, COALESCE(s.last_used_at, s.created_at) AS last_used_at,
               s.user_agent, s.ip_address
        FROM auth_sessions s
        WHERE s.user_id = ? AND {_SESSION_ALIVE}
        ORDER BY last_used_at DESC, s.id DESC
        """,
        (user_id,),
    ).fetchall()
    return [
        {
            "id": r["id"], "current": r["token_hash"] == th, "created_at": r["created_at"],
            "last_used_at": r["last_used_at"], "user_agent": r["user_agent"], "ip_address": r["ip_address"],
        }
        for r in rows
    ]


def revoke_other_sessions(conn: sqlite3.Connection, user_id: int, token: str) -> int:
    """Cierra las demás sesiones abiertas del usuario, todas menos la de *token*. Devuelve cuántas."""
    cur = conn.execute(
        f"""
        UPDATE auth_sessions AS s
        SET revoked_at = CURRENT_TIMESTAMP
        WHERE s.user_id = ? AND s.token_hash != ? AND {_SESSION_ALIVE}
        """,
        (user_id, hash_token(token)),
    )
    return cur.rowcount


def confirm_password_unchanged(conn: sqlite3.Connection, user_id: int, verified_hash: str) -> None:
    """Takes the write lock and raises CredentialsChanged if the user's password is no longer the one of
    `verified_hash`: a change authorized with it, still under way, must not undo a password reset. A login that only made
    the hash stronger in between also counts as a change (once per user, and trying again works)."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None or row["password_hash"] != verified_hash:
        raise CredentialsChanged("La contraseña ha cambiado mientras tanto")


def update_username(conn: sqlite3.Connection, user_id: int, new_username: str) -> None:
    """Rename a user. Raises sqlite3.IntegrityError if the name is taken."""
    conn.execute(
        "UPDATE users SET username = ? WHERE id = ?",
        (new_username, user_id),
    )


def update_password(
    conn: sqlite3.Connection, user_id: int, new_password: str, keep_token: Optional[str] = None,
    verified_hash: Optional[str] = None,
) -> None:
    """Change the password and revoke every session of the user except *keep_token*, and every MCP token.
    `verified_hash`: the one the current password was checked against; CredentialsChanged if it isn't there any more."""
    ph = hash_password(new_password)  # slow: before the write lock
    if verified_hash is not None:
        confirm_password_unchanged(conn, user_id, verified_hash)
    conn.execute(
        "UPDATE users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (ph, user_id),
    )
    # Cambiar la contraseña tras una fuga tiene que echar al que tenga un token viejo.
    conn.execute(
        """
        UPDATE auth_sessions
        SET revoked_at = CURRENT_TIMESTAMP
        WHERE user_id = ? AND revoked_at IS NULL AND token_hash IS NOT ?
        """,
        (user_id, hash_token(keep_token) if keep_token else None),
    )
    # And every MCP client's token: they act for the admin, so a new password locks them out too.
    from ...services.mcp_tokens import revoke_all
    revoke_all(conn)


def create_mcp_token_for_session(
    conn: sqlite3.Connection, session_token: str, name: str, scope: str
) -> Optional[tuple[int, str]]:
    """A new MCP token, only if `session_token` is still alive once the insert holds the write lock: a password
    change either committed first (the session is dead, nothing is kept) or waits and then revokes this token too.
    None when the session died meanwhile. Raises mcp_tokens.InvalidToken. NO confirma."""
    from ...services.mcp_tokens import create_token
    conn.commit()  # the check must share the insert's transaction, not an earlier read
    created = create_token(conn, name, scope)
    alive = conn.execute(
        f"""
        SELECT 1 FROM auth_sessions s JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = ? AND {_SESSION_ALIVE} AND u.is_active = 1
        """,
        (hash_token(session_token),),
    ).fetchone()
    if not alive:
        conn.rollback()
        return None
    return created


def revoke_session(conn: sqlite3.Connection, token: str) -> bool:
    """Mark the session for *token* as revoked. Return True if found."""
    th = hash_token(token)
    cur = conn.execute(
        """
        UPDATE auth_sessions
        SET revoked_at = CURRENT_TIMESTAMP
        WHERE token_hash = ? AND revoked_at IS NULL
        """,
        (th,),
    )
    return cur.rowcount > 0

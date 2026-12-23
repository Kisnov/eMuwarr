"""Access: what breaking the code on purpose showed no test was watching."""
from __future__ import annotations

import base64
import hashlib

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.services import backup_service, mcp_tokens
from emuwarez_uploadrr.web import security
from emuwarez_uploadrr.web.services import auth_service

PASSWORD = "TestPass1!secret"


@pytest.fixture
def db_conn(isolated_db):
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    yield conn
    conn.close()


def _weak_hash(password: str) -> str:
    """The same format with fewer iterations: what an older version stored."""
    salt = b"s" * 32
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 1000, dklen=32)
    prefix = security.DUMMY_PASSWORD_HASH.split("$")[0]
    return f"{prefix}$1000${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def test_a_stored_password_in_another_format_lets_nobody_in():
    good = _weak_hash(PASSWORD)
    prefix, iterations, salt, digest = good.split("$")
    assert security.verify_password(PASSWORD, good)
    # Right salt and digest: only the unknown algorithm, or the unreadable number, can refuse them.
    for stored in ("", "sin-formato", f"otro${iterations}${salt}${digest}", f"{prefix}$muchas${salt}${digest}"):
        assert security.verify_password(PASSWORD, stored) is False


@pytest.mark.parametrize("restoring", [True, False])
def test_an_old_password_hash_is_renewed_at_login_but_not_during_a_restore(db_conn, monkeypatch, restoring):
    user = auth_service.create_user(db_conn, "admin", PASSWORD)
    weak = _weak_hash(PASSWORD)
    db_conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (weak, user))
    db_conn.commit()
    monkeypatch.setattr(backup_service, "restore_running", lambda: restoring)

    auth_service.authenticate(db_conn, "admin", PASSWORD)
    db_conn.commit()

    stored = db_conn.execute("SELECT password_hash FROM users WHERE id = ?", (user,)).fetchone()[0]
    assert (stored == weak) is restoring
    assert security.verify_password(PASSWORD, stored)


def test_a_session_that_died_leaves_no_mcp_token(db_conn):
    user = auth_service.create_user(db_conn, "admin", PASSWORD)
    session = auth_service.create_session(db_conn, user)
    auth_service.revoke_session(db_conn, session)
    db_conn.commit()

    assert auth_service.create_mcp_token_for_session(db_conn, session, "cliente", mcp_tokens.READ) is None
    db_conn.commit()  # what the request does at its end: the refused token must not be waiting in the transaction
    assert db_conn.execute("SELECT count(*) FROM mcp_tokens").fetchone()[0] == 0

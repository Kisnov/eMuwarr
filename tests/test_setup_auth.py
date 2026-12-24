"""Tests for Phase 3: setup wizard + local authentication.

Run with:
    .venv/bin/pytest tests/test_setup_auth.py -v
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# Security unit tests
# ---------------------------------------------------------------------------

def test_hash_password_and_verify():
    from emuwarez_uploadrr.web.security import hash_password, verify_password
    pw = "MySecure!Pass1"
    h = hash_password(pw)
    assert h.startswith("pbkdf2_sha256$600000$")
    assert verify_password(pw, h)
    assert not verify_password("WrongPass!1A", h)


def test_hash_password_unique_salts():
    from emuwarez_uploadrr.web.security import hash_password
    h1 = hash_password("SamePass1!")
    h2 = hash_password("SamePass1!")
    assert h1 != h2


def _old_hash(password: str, iterations: int = 210_000) -> str:
    """A hash in the stored format as an earlier version made it, with fewer iterations."""
    import base64
    import hashlib
    salt = bytes(range(32))
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations, dklen=32)
    return f"pbkdf2_sha256${iterations}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def test_a_hash_with_fewer_iterations_still_verifies_and_asks_for_a_rehash():
    from emuwarez_uploadrr.web.security import hash_password, needs_rehash, verify_password
    old = _old_hash("MySecure!Pass1")
    assert verify_password("MySecure!Pass1", old) and not verify_password("WrongPass!1A", old)
    assert needs_rehash(old)
    assert not needs_rehash(hash_password("MySecure!Pass1"))
    assert needs_rehash("bcrypt$12$x$y") and needs_rehash("garbage")


def test_login_redoes_an_old_hash_without_counting_as_a_password_change(client, isolated_db):
    """The stronger hash replaces the old one at the next good login; a wrong password changes nothing, and neither
    the other sessions nor `updated_at` (it clears lockouts) are touched."""
    import sqlite3
    client.post("/api/setup/admin", json={"username": "admin", "password": "Secure!Pass1234"})
    other = client.post("/api/auth/login", json={"username": "admin", "password": "Secure!Pass1234"}).json()["token"]
    db_file = str(isolated_db / "emuwarez_uploadrr.db")
    conn = sqlite3.connect(db_file)
    conn.execute("UPDATE users SET password_hash = ?, updated_at = created_at", (_old_hash("Secure!Pass1234"),))
    conn.commit()
    conn.close()

    assert client.post("/api/auth/login", json={"username": "admin", "password": "WrongPass1!"}).status_code == 401
    conn = sqlite3.connect(db_file)
    assert conn.execute("SELECT password_hash FROM users").fetchone()[0].startswith("pbkdf2_sha256$210000$")
    conn.close()

    assert client.post("/api/auth/login", json={"username": "admin", "password": "Secure!Pass1234"}).status_code == 200
    conn = sqlite3.connect(db_file)
    stored, changed = conn.execute("SELECT password_hash, updated_at > created_at FROM users").fetchone()
    conn.close()
    assert stored.startswith("pbkdf2_sha256$600000$") and not changed
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {other}"}).status_code == 200
    assert client.post("/api/auth/login", json={"username": "admin", "password": "Secure!Pass1234"}).status_code == 200


def _admin_with_old_hash(client, isolated_db) -> str:
    """Creates the admin and gives it a hash as an earlier version made it; returns the database file."""
    import sqlite3
    client.post("/api/setup/admin", json={"username": "admin", "password": "Secure!Pass1234"})
    db_file = str(isolated_db / "emuwarez_uploadrr.db")
    conn = sqlite3.connect(db_file)
    conn.execute("UPDATE users SET password_hash = ?, updated_at = created_at", (_old_hash("Secure!Pass1234"),))
    conn.commit()
    conn.close()
    return db_file


def _stored_hash(db_file: str) -> str:
    import sqlite3
    conn = sqlite3.connect(db_file)
    try:
        return conn.execute("SELECT password_hash FROM users").fetchone()[0]
    finally:
        conn.close()


def test_the_rehash_never_undoes_a_password_changed_meanwhile(client, isolated_db, monkeypatch):
    """The stronger hash is computed before the login writes anything (another writer is not kept waiting through
    the slow PBKDF2 run) and only replaces the hash that was verified: a password changed in between stays."""
    import sqlite3
    from emuwarez_uploadrr.web.services import auth_service
    db_file = _admin_with_old_hash(client, isolated_db)
    real_hash = auth_service.hash_password
    changed = real_hash("Changed!Pass1234")

    def change_meanwhile(password):
        conn = sqlite3.connect(db_file, timeout=0.5)
        conn.execute("UPDATE users SET password_hash = ?", (changed,))
        conn.commit()
        conn.close()
        return real_hash(password)

    monkeypatch.setattr(auth_service, "hash_password", change_meanwhile)
    # And the login that used the replaced password ends there: no session outlives the change.
    assert client.post("/api/auth/login", json={"username": "admin", "password": "Secure!Pass1234"}).status_code == 401
    assert _stored_hash(db_file) == changed
    conn = sqlite3.connect(db_file)
    assert conn.execute("SELECT COUNT(*) FROM auth_sessions").fetchone()[0] == 0
    conn.close()


def test_two_logins_that_upgrade_the_same_old_hash_both_get_in(client, isolated_db, monkeypatch):
    import sqlite3
    from emuwarez_uploadrr.web.services import auth_service
    db_file = _admin_with_old_hash(client, isolated_db)
    real_hash = auth_service.hash_password

    def the_other_login_first(password):
        conn = sqlite3.connect(db_file, timeout=0.5)
        conn.execute("UPDATE users SET password_hash = ?", (real_hash("Secure!Pass1234"),))
        conn.commit()
        conn.close()
        return real_hash(password)

    monkeypatch.setattr(auth_service, "hash_password", the_other_login_first)
    login = client.post("/api/auth/login", json={"username": "admin", "password": "Secure!Pass1234"})
    assert login.status_code == 200
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {login.json()['token']}"}).status_code == 200


def test_a_wrong_password_against_an_old_hash_costs_as_much_as_an_unknown_name(client, isolated_db, monkeypatch):
    """Until it is redone, an older hash runs fewer iterations: a wrong password for that user is padded up to the
    count an unknown name pays (DUMMY_PASSWORD_HASH), so the time does not tell the name exists."""
    from emuwarez_uploadrr.web import security
    _admin_with_old_hash(client, isolated_db)
    runs: list[int] = []

    class CountingHashlib:
        @staticmethod
        def pbkdf2_hmac(algo, password, salt, iterations, dklen=None):
            runs.append(iterations)
            return bytes(dklen or 32)

    monkeypatch.setattr(security, "hashlib", CountingHashlib)
    login = {"username": "admin", "password": "WrongPass1!"}
    assert client.post("/api/auth/login", json=login).status_code == 401
    old_user = sum(runs)
    runs.clear()
    assert client.post("/api/auth/login", json={**login, "username": "nobody"}).status_code == 401
    assert old_user == sum(runs) == 600_000


def test_no_rehash_while_a_restore_runs(client, isolated_db):
    """A restore compares the users before and after and gives up over a changed password hash: the login leaves the
    older one as it is until the restore ends."""
    from emuwarez_uploadrr.services import backup_service
    db_file = _admin_with_old_hash(client, isolated_db)
    login = {"username": "admin", "password": "Secure!Pass1234"}
    with backup_service._restaurando:
        assert client.post("/api/auth/login", json=login).status_code == 200
        assert _stored_hash(db_file).startswith("pbkdf2_sha256$210000$")
    assert client.post("/api/auth/login", json=login).status_code == 200
    assert _stored_hash(db_file).startswith("pbkdf2_sha256$600000$")


def test_no_rehash_when_a_restore_starts_during_the_hash(client, isolated_db, monkeypatch):
    """The stronger hash takes a while: a restore that starts meanwhile still finds the older one unchanged."""
    from emuwarez_uploadrr.services import backup_service
    from emuwarez_uploadrr.web.services import auth_service
    db_file = _admin_with_old_hash(client, isolated_db)
    real_hash = auth_service.hash_password

    def hash_then_restore_starts(password):
        result = real_hash(password)
        assert backup_service._restaurando.acquire(blocking=False)
        return result
    monkeypatch.setattr(auth_service, "hash_password", hash_then_restore_starts)
    try:
        resp = client.post("/api/auth/login", json={"username": "admin", "password": "Secure!Pass1234"})
        assert resp.status_code == 200
        assert backup_service.restore_running()
        assert _stored_hash(db_file).startswith("pbkdf2_sha256$210000$")
    finally:
        if backup_service._restaurando.locked():
            backup_service._restaurando.release()


def test_create_and_hash_token():
    from emuwarez_uploadrr.web.security import create_token, hash_token, verify_token
    token = create_token()
    assert len(token) >= 60
    th = hash_token(token)
    assert len(th) == 64  # SHA-256 hex
    assert verify_token(token, th)
    assert not verify_token("wrongtoken", th)


def test_password_strength_rules():
    from emuwarez_uploadrr.web.security import validate_password_strength
    assert validate_password_strength("short") is not None
    assert validate_password_strength("alllowercase123!") is not None
    assert validate_password_strength("ALLUPPERCASE123!") is not None
    assert validate_password_strength("NoDigitSymbol!!A") is not None
    assert validate_password_strength("NoSymbol1234Abcd") is not None
    assert validate_password_strength("ValidPass1!abcd") is None


# ---------------------------------------------------------------------------
# Setup status — initial (no DB)
# ---------------------------------------------------------------------------

def test_setup_status_initial(client):
    resp = client.get("/api/setup/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["initialized"] is False
    assert data["admin_configured"] is False
    assert data["next_step"] == "admin"


# ---------------------------------------------------------------------------
# POST /api/setup/admin
# ---------------------------------------------------------------------------

def test_create_admin_success(client):
    resp = client.post("/api/setup/admin", json={
        "username": "admin",
        "password": "Secure!Pass1234",
    })
    assert resp.status_code == 201
    data = resp.json()
    assert data["ok"] is True
    assert "admin" in data["message"]


def test_create_admin_weak_password(client):
    resp = client.post("/api/setup/admin", json={
        "username": "admin",
        "password": "weak",
    })
    assert resp.status_code == 422


def test_create_admin_duplicate(client):
    payload = {"username": "admin", "password": "Secure!Pass1234"}
    client.post("/api/setup/admin", json=payload)
    resp = client.post("/api/setup/admin", json=payload)
    assert resp.status_code == 409


@pytest.mark.parametrize("cabeceras", [{}, {"Content-Type": "text/plain"},
                                       {"Content-Type": "application/x-www-form-urlencoded"}])
def test_create_admin_requires_a_json_body(client, cabeceras):
    """Only a JSON body creates the first admin: a body a page on another site can send without a CORS preflight
    (no type, text/plain, a form) is refused and leaves the setup open. FastAPI's strict_content_type does it;
    this keeps it from being turned off."""
    import json
    cuerpo = json.dumps({"username": "admin", "password": "Secure!Pass1234"}).encode()
    resp = client.post("/api/setup/admin", content=cuerpo, headers=cabeceras)
    assert resp.status_code == 422
    assert client.get("/api/setup/status").json()["admin_configured"] is False
    resp = client.post("/api/auth/login", content=cuerpo, headers=cabeceras)
    assert resp.status_code == 422 and "token" not in resp.text


def test_setup_status_after_admin(client):
    client.post("/api/setup/admin", json={"username": "admin", "password": "Secure!Pass1234"})
    resp = client.get("/api/setup/status")
    data = resp.json()
    assert data["admin_configured"] is True
    assert data["next_step"] == "emu"


# ---------------------------------------------------------------------------
# Auth — login / me / logout
# ---------------------------------------------------------------------------

def test_login_success(client):
    client.post("/api/setup/admin", json={"username": "admin", "password": "Secure!Pass1234"})
    resp = client.post("/api/auth/login", json={"username": "admin", "password": "Secure!Pass1234"})
    assert resp.status_code == 200
    data = resp.json()
    assert "token" in data
    assert data["username"] == "admin"
    assert data["role"] == "admin"


def test_login_wrong_password(client):
    client.post("/api/setup/admin", json={"username": "admin", "password": "Secure!Pass1234"})
    resp = client.post("/api/auth/login", json={"username": "admin", "password": "WrongPass1!"})
    assert resp.status_code == 401


def test_login_wrong_username(client):
    client.post("/api/setup/admin", json={"username": "admin", "password": "Secure!Pass1234"})
    resp = client.post("/api/auth/login", json={"username": "nobody", "password": "Secure!Pass1234"})
    assert resp.status_code == 401


def test_me_with_valid_token(client, auth_headers):
    resp = client.get("/api/auth/me", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["username"] == "testadmin"
    assert data["role"] == "admin"
    assert "id" in data


def test_me_without_token(client):
    resp = client.get("/api/auth/me")
    assert resp.status_code == 401


def test_me_invalid_token(client):
    resp = client.get("/api/auth/me", headers={"Authorization": "Bearer faketoken123"})
    assert resp.status_code == 401


def test_logout_revokes_token(client):
    client.post("/api/setup/admin", json={"username": "admin", "password": "Secure!Pass1234"})
    login_resp = client.post("/api/auth/login", json={"username": "admin", "password": "Secure!Pass1234"})
    token = login_resp.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    logout_resp = client.post("/api/auth/logout", headers=headers)
    assert logout_resp.status_code == 200

    # After logout, the token should be invalid
    me_resp = client.get("/api/auth/me", headers=headers)
    assert me_resp.status_code == 401


# ---------------------------------------------------------------------------
# Protected endpoints return 401 without token
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("method,path", [
    ("GET", "/api/dashboard/summary"),
    ("GET", "/api/instances"),
    ("GET", "/api/library"),
    ("GET", "/api/requests"),
    ("GET", "/api/uploads"),
    ("GET", "/api/logs"),
])
def test_protected_endpoints_require_auth(client, method, path):
    if method == "GET":
        resp = client.get(path)
    else:
        resp = client.post(path, json={})
    assert resp.status_code == 401


def test_protected_endpoints_accessible_with_token(auth_headers, client):
    # Phase 4: dashboard/summary is now a real endpoint
    resp = client.get("/api/dashboard/summary", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    # Real response has library_total, not implemented=False
    assert "library_total" in data or "implemented" in data


# ---------------------------------------------------------------------------
# Setup steps (requires auth)
# ---------------------------------------------------------------------------

def _ok_test_result(service: str) -> dict:
    return {"ok": True, "service": service, "status": "connected", "message": "Conexión correcta"}


def _fail_test_result(service: str) -> dict:
    return {"ok": False, "service": service, "status": "invalid_key", "message": f"API key de {service} inválida"}


def test_setup_tmdb_success(client, auth_headers, monkeypatch):
    # TMDb is mandatory now: setup_tmdb() live-tests the key before saving it.
    monkeypatch.setattr(
        "emuwarez_uploadrr.services.integration_tests.test_tmdb_connection",
        lambda *a, **k: _ok_test_result("tmdb"),
    )
    resp = client.post(
        "/api/setup/tmdb",
        json={"api_key": "abc123tmdb"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["ok"] is True

    status_resp = client.get("/api/setup/status")
    assert status_resp.json()["tmdb_configured"] is True


def test_setup_tmdb_rejects_invalid_key(client, auth_headers, monkeypatch):
    monkeypatch.setattr(
        "emuwarez_uploadrr.services.integration_tests.test_tmdb_connection",
        lambda *a, **k: _fail_test_result("tmdb"),
    )
    resp = client.post("/api/setup/tmdb", json={"api_key": "bad"}, headers=auth_headers)
    assert resp.status_code == 400

    status_resp = client.get("/api/setup/status")
    assert status_resp.json()["tmdb_configured"] is False


def test_setup_emu_success(client, auth_headers, monkeypatch):
    # eMuwarez is mandatory: setup_emu() live-tests the key before saving it.
    monkeypatch.setattr(
        "emuwarez_uploadrr.services.integration_tests.test_emuwarez_connection",
        lambda *a, **k: _ok_test_result("emuwarez"),
    )
    resp = client.post(
        "/api/setup/tracker",
        json={"api_key": "abc123emu"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["ok"] is True

    status_resp = client.get("/api/setup/status")
    assert status_resp.json()["tracker_configured"] is True


def test_setup_emu_no_guarda_una_url_propia(client, auth_headers, monkeypatch):
    """eMuwarez va siempre a su URL fija: una url en la petición ni se prueba ni se guarda."""
    from emuwarez_uploadrr.database import connect, db_path, get_setting_canonical
    urls = []
    monkeypatch.setattr(
        "emuwarez_uploadrr.services.integration_tests.test_emuwarez_connection",
        lambda *a, **k: urls.append(k.get("base_url")) or _ok_test_result("emuwarez"),
    )
    resp = client.post("/api/setup/tracker", json={"api_key": "abc123emu", "endpoint_url": "https://emu.example.com/api"},
                       headers=auth_headers)
    assert resp.status_code == 200
    assert urls == [None]
    with connect(db_path()) as conn:
        assert get_setting_canonical(conn, "emu.endpoint_url") is None


def test_setup_emu_rejects_invalid_key(client, auth_headers, monkeypatch):
    monkeypatch.setattr(
        "emuwarez_uploadrr.services.integration_tests.test_emuwarez_connection",
        lambda *a, **k: _fail_test_result("emuwarez"),
    )
    resp = client.post("/api/setup/tracker", json={"api_key": "bad"}, headers=auth_headers)
    assert resp.status_code == 400

    status_resp = client.get("/api/setup/status")
    assert status_resp.json()["tracker_configured"] is False


def test_setup_instance_success(client, auth_headers):
    resp = client.post(
        "/api/setup/instances",
        json={"type": "radarr", "name": "Radarr principal", "url": "http://radarr:7878", "api_key": "key1"},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    assert resp.json()["ok"] is True

    status_resp = client.get("/api/setup/status")
    assert status_resp.json()["radarr_instances"] == 1


def test_setup_instance_invalid_type(client, auth_headers):
    resp = client.post(
        "/api/setup/instances",
        json={"type": "jellyfin", "name": "J", "url": "http://j:8096", "api_key": "k"},
        headers=auth_headers,
    )
    assert resp.status_code == 422


def test_setup_complete_fails_without_tmdb_or_emu(client, auth_headers):
    # TMDb and one tracker are mandatory — instances/Uploadrr stay skippable,
    # but completing without a validated TMDb/tracker key must be blocked.
    resp = client.post("/api/setup/complete", headers=auth_headers)
    assert resp.status_code == 400
    assert "tracker" in resp.json()["detail"]
    assert "tmdb" in resp.json()["detail"]


def test_any_tracker_finishes_the_setup(client, auth_headers, monkeypatch):
    tested = []

    def _probe(*_a, **kwargs):
        tested.append(kwargs["tracker"])
        return _ok_test_result("nobs")

    monkeypatch.setattr("emuwarez_uploadrr.services.integration_tests.test_emuwarez_connection", _probe)
    monkeypatch.setattr("emuwarez_uploadrr.services.integration_tests.test_tmdb_connection",
                        lambda *a, **k: _ok_test_result("tmdb"))
    offered = client.get("/api/setup/status").json()["trackers"]
    assert offered[0]["id"] == "emu" and "nobs" in {t["id"] for t in offered}
    assert "lt" not in {t["id"] for t in offered}  # nothing can be uploaded there yet

    saved = client.post("/api/setup/tracker", json={"api_key": "clave-nobs", "tracker": "nobs"}, headers=auth_headers)
    assert saved.status_code == 200 and tested == ["nobs"]
    client.post("/api/setup/tmdb", json={"api_key": "tmdb_key"}, headers=auth_headers)
    assert client.post("/api/setup/complete", headers=auth_headers).status_code == 200

    settings = client.get("/api/settings", headers=auth_headers).json()
    assert settings["emu_api_key_configured"] is False
    assert next(t for t in settings["other_trackers"] if t["id"] == "nobs")["configured"] is True


@pytest.mark.parametrize("tracker", ["lt", "nope"])
def test_setup_refuses_a_tracker_it_can_not_upload_to(client, auth_headers, tracker):
    resp = client.post("/api/setup/tracker", json={"api_key": "clave", "tracker": tracker}, headers=auth_headers)
    assert resp.status_code == 400
    assert client.get("/api/setup/status").json()["tracker_configured"] is False


def test_full_setup_flow(client, auth_headers, monkeypatch):
    """Complete the entire setup wizard end to end."""
    monkeypatch.setattr(
        "emuwarez_uploadrr.services.integration_tests.test_tmdb_connection",
        lambda *a, **k: _ok_test_result("tmdb"),
    )
    monkeypatch.setattr(
        "emuwarez_uploadrr.services.integration_tests.test_emuwarez_connection",
        lambda *a, **k: _ok_test_result("emuwarez"),
    )
    client.post("/api/setup/tmdb",
                json={"api_key": "tmdb_key_e2e"}, headers=auth_headers)
    client.post("/api/setup/tracker",
                json={"api_key": "emu_key_e2e"}, headers=auth_headers)
    client.post("/api/setup/instances",
                json={"type": "radarr", "name": "Radarr E2E", "url": "http://radarr:7878", "api_key": "r"},
                headers=auth_headers)

    complete_resp = client.post("/api/setup/complete", headers=auth_headers)
    assert complete_resp.status_code == 200

    status_resp = client.get("/api/setup/status")
    data = status_resp.json()
    assert data["initialized"] is True
    assert data["next_step"] is None


# ---------------------------------------------------------------------------
# Token not in DB (no secrets logged)
# ---------------------------------------------------------------------------

def test_token_not_stored_as_clear(client, isolated_db):
    """Verify the raw token is NOT stored in the DB."""
    import sqlite3
    from emuwarez_uploadrr.web.security import hash_token

    client.post("/api/setup/admin", json={"username": "admin", "password": "Secure!Pass1234"})
    login_resp = client.post("/api/auth/login", json={"username": "admin", "password": "Secure!Pass1234"})
    token = login_resp.json()["token"]

    db_file = str(isolated_db / "emuwarez_uploadrr.db")
    conn = sqlite3.connect(db_file)
    rows = conn.execute("SELECT token_hash FROM auth_sessions").fetchall()
    conn.close()

    stored_hashes = [r[0] for r in rows]
    assert token not in stored_hashes, "El token claro NO debe guardarse en la BD"
    expected_hash = hash_token(token)
    assert expected_hash in stored_hashes, "El hash del token debe estar en la BD"


# ---------------------------------------------------------------------------
# Change credentials
# ---------------------------------------------------------------------------

def test_change_password_success(client, auth_headers):
    resp = client.post("/api/auth/change-credentials", headers=auth_headers, json={
        "current_password": "TestPass1!secret",
        "new_password": "NewerPass2!secret",
    })
    assert resp.status_code == 200, resp.text
    # Old password no longer works, new one does.
    old = client.post("/api/auth/login", json={"username": "testadmin", "password": "TestPass1!secret"})
    assert old.status_code == 401
    new = client.post("/api/auth/login", json={"username": "testadmin", "password": "NewerPass2!secret"})
    assert new.status_code == 200


def test_change_password_revokes_other_sessions(client, auth_headers):
    otra = client.post("/api/auth/login", json={"username": "testadmin", "password": "TestPass1!secret"}).json()["token"]
    resp = client.post("/api/auth/change-credentials", headers=auth_headers, json={
        "current_password": "TestPass1!secret",
        "new_password": "NewerPass2!secret",
    })
    assert resp.status_code == 200, resp.text
    # La sesión que cambia la contraseña sigue; la otra ya no vale.
    assert client.get("/api/auth/me", headers=auth_headers).status_code == 200
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {otra}"}).status_code == 401


def test_reset_password_revokes_every_session(client, auth_headers):
    from emuwarez_uploadrr.database import connect, db_path
    from emuwarez_uploadrr.web.services.auth_service import get_user_by_username, update_password
    # Lo que hace `web reset-password`: sin token que conservar.
    with connect(db_path()) as conn:
        update_password(conn, get_user_by_username(conn, "testadmin")["id"], "NewerPass2!secret")
        conn.commit()
    assert client.get("/api/auth/me", headers=auth_headers).status_code == 401


def test_concurrent_create_admin_creates_only_one(client):
    import threading

    from emuwarez_uploadrr.database import connect, db_path
    from emuwarez_uploadrr.web.app import create_app

    client.get("/api/setup/status")  # crea las tablas
    for ronda in range(3):
        with connect(db_path()) as conn:
            conn.execute("DELETE FROM users")
            conn.commit()
        # Los dos hilos y este: ninguno pide nada hasta que los tres han llegado.
        salida = threading.Barrier(3)
        estados = []

        def crear(nombre):
            otro = TestClient(create_app())
            salida.wait()
            r = otro.post("/api/setup/admin", json={"username": nombre, "password": "TestPass1!secret"})
            estados.append(r.status_code)

        hilos = [threading.Thread(target=crear, args=(f"admin{ronda}{i}",)) for i in range(2)]
        for h in hilos:
            h.start()
        salida.wait()
        for h in hilos:
            h.join()
        with connect(db_path()) as conn:
            admins = conn.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]
        assert admins == 1, estados
        assert sorted(estados)[0] == 201 and sorted(estados)[1] in (400, 409)


def test_change_username_success(client, auth_headers):
    resp = client.post("/api/auth/change-credentials", headers=auth_headers, json={
        "current_password": "TestPass1!secret",
        "new_username": "renamedadmin",
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["username"] == "renamedadmin"
    new = client.post("/api/auth/login", json={"username": "renamedadmin", "password": "TestPass1!secret"})
    assert new.status_code == 200


@pytest.mark.parametrize("change", [{"new_password": "NewerPass2!secret"}, {"new_username": "renamedadmin"},
                                    {"new_password": "NewerPass2!secret", "new_username": "renamedadmin"}])
def test_a_change_under_way_does_not_undo_a_password_reset(client, auth_headers, monkeypatch, change):
    """The current password was right when it was checked, and a reset replaced it before the change was written."""
    from emuwarez_uploadrr.database import connect, db_path
    from emuwarez_uploadrr.web import security
    from emuwarez_uploadrr.web.services.auth_service import get_user_by_username, update_password
    real = security.verify_password

    def reset_after_the_check(password, stored):
        ok = real(password, stored)
        with connect(db_path()) as conn:
            update_password(conn, get_user_by_username(conn, "testadmin")["id"], "ResetPass3!secret")
            conn.commit()
        return ok

    with monkeypatch.context() as during:
        during.setattr(security, "verify_password", reset_after_the_check)
        resp = client.post("/api/auth/change-credentials", headers=auth_headers,
                           json={"current_password": "TestPass1!secret", **change})
    assert resp.status_code == 409, resp.text
    assert client.post("/api/auth/login", json={"username": "testadmin", "password": "ResetPass3!secret"}).status_code == 200


def test_change_credentials_wrong_current_password(client, auth_headers):
    resp = client.post("/api/auth/change-credentials", headers=auth_headers, json={
        "current_password": "WrongOne1!",
        "new_password": "NewerPass2!secret",
    })
    # 400, not 401 — the frontend treats any 401 as "session expired" and
    # clears the active token, which must not happen just for a typo'd
    # current password.
    assert resp.status_code == 400


def test_change_credentials_weak_new_password(client, auth_headers):
    resp = client.post("/api/auth/change-credentials", headers=auth_headers, json={
        "current_password": "TestPass1!secret",
        "new_password": "weak",
    })
    assert resp.status_code == 422


def test_change_credentials_nothing_to_change(client, auth_headers):
    resp = client.post("/api/auth/change-credentials", headers=auth_headers, json={
        "current_password": "TestPass1!secret",
    })
    assert resp.status_code == 400


def test_change_credentials_requires_auth(client):
    resp = client.post("/api/auth/change-credentials", json={
        "current_password": "TestPass1!secret",
        "new_password": "NewerPass2!secret",
    })
    assert resp.status_code == 401

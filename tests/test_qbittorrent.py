"""Tests for the qBittorrent WebUI connection test (integration + endpoint)."""
from __future__ import annotations

import os

import pytest

from emuwarez_uploadrr.integrations import qbittorrent as qb
from tests.http_falso import falla_conexion, respuesta


def _login(body: str, cookie: str = "", status: int = 200):
    """What the WebUI answers to /auth/login."""
    return respuesta(status, cuerpo=body, headers={"Set-Cookie": cookie} if cookie else None)


def _fake_qbit(http_falso, login_response, version: str = "5.2.3"):
    """Route /auth/login to login_response and /app/version to a fixed version."""
    def atiende(request):
        if request.url.path.endswith("/app/version"):
            return respuesta(200, cuerpo=version)
        return login_response
    http_falso.responde(atiende)


def test_login_ok_qbittorrent_5x(http_falso):
    """5.x answers 204 with an empty body and a port-scoped QBT_SID cookie."""
    _fake_qbit(http_falso, _login(
        "", cookie="QBT_SID_8085=Br4UJJJC06jn; HttpOnly; SameSite=Lax; path=/", status=204))
    r = qb.qbit_test_connection("http://qbit", "8085", "admin", "adminadmin")
    assert r["ok"] is True
    assert r["version"] == "5.2.3"


def test_login_ok_qbittorrent_4x(http_falso):
    """4.x answers 200 with the body "Ok." and a plain SID cookie."""
    _fake_qbit(http_falso, _login("Ok.", cookie="SID=abc123; path=/"), version="4.6.0")
    r = qb.qbit_test_connection("http://qbit", "8080", "admin", "x")
    assert r["ok"] is True
    assert r["version"] == "4.6.0"


@pytest.mark.parametrize("url,cookie,esperada", [
    ("http://qbit", "QBT_SID_8085=Br4UJJJC06jn; HttpOnly; SameSite=Lax; path=/", "QBT_SID_8085=Br4UJJJC06jn"),
    ("http://192.168.1.10", "SID=abc123; path=/", "SID=abc123"),
    ("http://qbittorrent.lan", "SID=abc123; HttpOnly; path=/", "SID=abc123"),
])
def test_la_cookie_del_login_viaja_en_la_peticion_de_la_version(http_falso, url, cookie, esperada):
    """La sesión del inicio de sesión se guarda y la versión se pide con ella, con el Referer que exige la WebUI."""
    _fake_qbit(http_falso, _login("Ok.", cookie=cookie))
    r = qb.qbit_test_connection(url, "8085", "admin", "x")
    assert r == {"ok": True, "version": "5.2.3"}
    login, version = http_falso.peticiones
    assert login.method == "POST" and login.url.path == "/api/v2/auth/login"
    assert login.content == b"username=admin&password=x"
    assert login.headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert login.headers["Referer"] == f"{url}:8085"
    assert "Cookie" not in login.headers
    assert version.headers["Cookie"] == esperada
    assert version.headers["Referer"] == f"{url}:8085"


def test_la_sesion_no_pasa_de_una_prueba_a_otra(http_falso):
    _fake_qbit(http_falso, _login("Ok.", cookie="SID=primera; path=/"))
    qb.qbit_test_connection("http://qbit", "8080", "admin", "x")
    _fake_qbit(http_falso, _login("Ok."))
    qb.qbit_test_connection("http://qbit", "8080", "admin", "x")
    assert "Cookie" not in http_falso.peticiones[-2].headers
    assert "Cookie" not in http_falso.peticiones[-1].headers


def test_login_bad_credentials_qbittorrent_5x(http_falso):
    """5.x answers 401 instead of the old "Fails." body."""
    _fake_qbit(http_falso, respuesta(401))
    r = qb.qbit_test_connection("http://qbit", "8085", "admin", "mala")
    assert r["ok"] is False
    assert r["error"] == qb.BAD_LOGIN_ERROR


def test_login_403_and_other_http_errors(http_falso):
    _fake_qbit(http_falso, respuesta(403))
    assert "403" in qb.qbit_test_connection("http://qbit", "8080", "admin", "x")["error"]
    _fake_qbit(http_falso, respuesta(502))
    assert qb.qbit_test_connection("http://qbit", "8080", "admin", "x")["error"] == (
        "qBittorrent no está disponible ahora mismo (HTTP 502). Vuelve a probar más tarde.")


def test_login_connection_error_is_reported(http_falso):
    _fake_qbit(http_falso, falla_conexion("[Errno 111] Connection refused"))
    r = qb.qbit_test_connection("http://qbit", "8080", "admin", "x")
    assert r == {"ok": False, "error": "qBittorrent rechaza la conexión: ¿está encendido y en ese puerto?"}


def test_a_failed_version_request_still_logs_in(http_falso):
    def atiende(request):
        if request.url.path.endswith("/app/version"):
            return respuesta(403)
        return _login("Ok.")
    http_falso.responde(atiende)
    assert qb.qbit_test_connection("http://qbit", "8080", "admin", "x") == {"ok": True, "version": None}


def test_login_bad_credentials_qbittorrent_4x(http_falso):
    _fake_qbit(http_falso, _login("Fails."))
    r = qb.qbit_test_connection("http://qbit", "8080", "admin", "mala")
    assert r["ok"] is False
    assert r["error"] == qb.BAD_LOGIN_ERROR


def test_login_unexpected_body_is_reported(http_falso):
    _fake_qbit(http_falso, _login("<html>nginx</html>"))
    r = qb.qbit_test_connection("http://qbit", "8080", "admin", "x")
    assert r["ok"] is False
    assert "Respuesta inesperada" in r["error"]


@pytest.mark.parametrize("cookie,expected", [
    ("SID=abc; path=/", True),                      # 4.x
    ("QBT_SID_8085=abc; HttpOnly", True),           # 5.x, non-default port
    ("QBT_SID_8080=abc", True),
    ("", False),
    ("other=abc; path=/", False),
])
def test_has_session_cookie(cookie, expected):
    assert qb._has_session_cookie(cookie) is expected


def test_build_base_url_appends_port():
    assert qb.build_base_url("127.0.0.1", "8080") == "http://127.0.0.1:8080"
    assert qb.build_base_url("http://host", 9000) == "http://host:9000"
    # explicit port already present → keep it
    assert qb.build_base_url("http://host:1234", "8080") == "http://host:1234"
    assert qb.build_base_url("", "8080") == ""


def test_service_test_not_configured(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.integration_tests import test_qbit_connection
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    r = test_qbit_connection(conn=conn)
    assert r["ok"] is False
    assert r["status"] == "not_configured"


def test_endpoint_qbit_login_ok(client, auth_headers, monkeypatch):
    monkeypatch.setattr(
        "emuwarez_uploadrr.integrations.qbittorrent.qbit_test_connection",
        lambda *a, **k: {"ok": True, "version": "4.6.0"},
    )
    resp = client.post("/api/integrations/test/qbit",
                       json={"url": "http://127.0.0.1", "port": "8080", "username": "admin", "password": "x"},
                       headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["service"] == "qbittorrent"


def test_endpoint_qbit_bad_credentials(client, auth_headers, monkeypatch):
    monkeypatch.setattr(
        "emuwarez_uploadrr.integrations.qbittorrent.qbit_test_connection",
        lambda *a, **k: {"ok": False, "error": "Usuario o contraseña de qBittorrent incorrectos"},
    )
    resp = client.post("/api/integrations/test/qbit",
                       json={"url": "http://127.0.0.1", "port": "8080", "username": "admin", "password": "bad"},
                       headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["ok"] is False


def test_settings_roundtrip_qbit(client, auth_headers):
    """El puerto ya no es un ajuste: va dentro de la url. En su hueco está el
    tag que qBittorrent le pone al torrent."""
    client.put("/api/settings", json={
        "qbit_url": "http://192.168.0.5:9090", "qbit_tag": "Subidas",
        "qbit_username": "me", "qbit_password": "secret",
    }, headers=auth_headers)
    s = client.get("/api/settings", headers=auth_headers).json()
    assert s["qbit_url"] == "http://192.168.0.5:9090"
    assert s["qbit_tag"] == "Subidas"
    assert s["qbit_username"] == "me"
    assert s["qbit_configured"] is True
    assert s["qbit_password_configured"] is True
    # password never echoed back
    assert "secret" not in client.get("/api/settings", headers=auth_headers).text


def test_settings_rejects_invalid_qbit_url(client, auth_headers):
    r = client.put("/api/settings", json={"qbit_url": "not-a-url"}, headers=auth_headers)
    assert r.status_code == 422


def test_settings_accepts_valid_qbit_url(client, auth_headers):
    r = client.put("/api/settings", json={"qbit_url": "http://192.168.0.5"}, headers=auth_headers)
    assert r.status_code == 200


def test_settings_empty_qbit_url_ok(client, auth_headers):
    r = client.put("/api/settings", json={"qbit_url": ""}, headers=auth_headers)
    assert r.status_code == 200


def test_setup_qbit_rejects_invalid_url(client, auth_headers):
    r = client.post("/api/setup/qbit", json={"url": "ftp://x"}, headers=auth_headers)
    assert r.status_code == 422


def test_service_version_label_not_duplicated(isolated_db, monkeypatch):
    """qBittorrent reports "v5.2.3" already — the message must not read "vv5.2.3"."""
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.integration_tests import test_qbit_connection
    from emuwarez_uploadrr.services.settings import set_setting
    monkeypatch.setattr(
        "emuwarez_uploadrr.integrations.qbittorrent.qbit_test_connection",
        lambda *a, **k: {"ok": True, "version": "v5.2.3"},
    )
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    set_setting(conn, "qbit.url", "http://qbit")
    r = test_qbit_connection(conn=conn)
    assert r["ok"] is True
    assert r["message"] == "Conexión correcta (v5.2.3)"


def test_service_version_label_adds_v_when_missing(isolated_db, monkeypatch):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.integration_tests import test_qbit_connection
    from emuwarez_uploadrr.services.settings import set_setting
    monkeypatch.setattr(
        "emuwarez_uploadrr.integrations.qbittorrent.qbit_test_connection",
        lambda *a, **k: {"ok": True, "version": "4.6.0"},
    )
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    set_setting(conn, "qbit.url", "http://qbit")
    r = test_qbit_connection(conn=conn)
    assert r["message"] == "Conexión correcta (v4.6.0)"


# ---------------------------------------------------------------------------
# El puerto deja de ser un campo y pasa a ir dentro de la URL
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("url,host,port", [
    ("http://192.168.0.136:8082", "http://192.168.0.136", "8082"),
    ("http://192.168.0.136", "http://192.168.0.136", "80"),      # por defecto del esquema
    ("https://qbit.midominio.com", "https://qbit.midominio.com", "443"),
    ("https://qbit.midominio.com:9443", "https://qbit.midominio.com", "9443"),
    ("192.168.0.5:8080", "http://192.168.0.5", "8080"),          # sin esquema
    ("http://[::1]:8080", "http://[::1]", "8080"),               # IPv6
    ("http://host:8080/", "http://host", "8080"),                # barra final
    ("", "", ""),
])
def test_split_base_url(url, host, port):
    from emuwarez_uploadrr.integrations.qbittorrent import split_base_url
    assert split_base_url(url) == (host, port)


def test_split_and_build_are_inverses():
    """Uploadrr quiere host y puerto separados, la app guarda una sola url:
    partir y volver a juntar no puede cambiar a dónde se llama."""
    from emuwarez_uploadrr.integrations.qbittorrent import build_base_url, split_base_url
    for url in ("http://192.168.0.136:8082", "https://qbit.midominio.com:9443", "http://[::1]:8080"):
        host, port = split_base_url(url)
        assert build_base_url(host, port) == url


def test_migration_folds_the_stored_port_into_the_url(isolated_db):
    """Al quitar el campo Puerto, a quien ya lo tuviera configurado se le
    quedaría la url sin puerto y qBittorrent dejaría de conectar sin decir
    nada. La migración lo mete dentro."""
    import os
    from emuwarez_uploadrr.database import connect, init_db, _migrate_qbit_port_into_url
    os.environ["CONFIG_DIR"] = str(isolated_db)
    conn = connect()
    init_db(conn)
    conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('qbit.url', 'http://192.168.0.136')")
    conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('qbit.port', '8082')")
    conn.commit()

    _migrate_qbit_port_into_url(conn)
    conn.commit()

    url = conn.execute("SELECT value FROM settings WHERE key = 'qbit.url'").fetchone()["value"]
    assert url == "http://192.168.0.136:8082"
    # Y el ajuste viejo desaparece: una sola fuente de verdad.
    assert conn.execute("SELECT value FROM settings WHERE key = 'qbit.port'").fetchone() is None


def test_migration_leaves_a_url_that_already_had_its_port_alone(isolated_db):
    import os
    from emuwarez_uploadrr.database import connect, init_db, _migrate_qbit_port_into_url
    os.environ["CONFIG_DIR"] = str(isolated_db)
    conn = connect()
    init_db(conn)
    conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('qbit.url', 'http://host:9999')")
    conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('qbit.port', '8080')")
    conn.commit()
    _migrate_qbit_port_into_url(conn)
    conn.commit()
    assert conn.execute("SELECT value FROM settings WHERE key = 'qbit.url'").fetchone()["value"] == "http://host:9999"


QUI = "http://qui:7476/proxy/clave-de-qui"


def test_settings_qui_is_a_secret_and_can_be_cleared(client, auth_headers):
    client.put("/api/settings", json={"qbit_qui_proxy_url": QUI}, headers=auth_headers)
    s = client.get("/api/settings", headers=auth_headers)
    assert s.json()["qbit_qui_configured"] is True and s.json()["qbit_configured"] is True
    assert "clave-de-qui" not in s.text

    client.put("/api/settings", json={"qbit_qui_proxy_url": ""}, headers=auth_headers)  # vacío: se queda
    assert client.get("/api/settings", headers=auth_headers).json()["qbit_qui_configured"] is True

    client.put("/api/settings", json={"qbit_qui_proxy_clear": True}, headers=auth_headers)
    assert client.get("/api/settings", headers=auth_headers).json()["qbit_qui_configured"] is False


def test_settings_rejects_invalid_qui_url(client, auth_headers):
    assert client.put("/api/settings", json={"qbit_qui_proxy_url": "qui:7476"}, headers=auth_headers).status_code == 422


def test_service_test_goes_through_qui_when_stored(isolated_db, monkeypatch):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.integration_tests import test_qbit_connection
    from emuwarez_uploadrr.services.settings import set_setting
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    set_setting(conn, "qbit.url", "http://qbit:8080")
    set_setting(conn, "qbit.qui_proxy_url", QUI)
    probado = []
    monkeypatch.setattr(qb, "qbit_test_connection", lambda *a, **k: probado.append(a) or {"ok": True, "version": "v5.1.0"})

    assert test_qbit_connection(conn=conn)["ok"] is True
    assert test_qbit_connection(url="http://otro:8080", username="u", password="p", conn=conn)["ok"] is True
    test_qbit_connection(url="http://otro:8080", username="u", password="p", qui_proxy_url="", conn=conn)

    assert probado == [(QUI, None, "", ""), (QUI, None, "", ""), ("http://otro:8080", None, "u", "p")]


# Whether qBittorrent finds the uploads folders at the same path (getDirectoryContent, 5.0 and later).

def _qbit_with_folders(http_falso, exists, *, missing_status=404, call=True):
    """A qBittorrent whose disk has the folders `exists` accepts; with `call=False`, one before 5.0."""
    def atiende(request):
        path = request.url.path
        if path.endswith("/auth/login"):
            return _login("Ok.", cookie="SID=abc; path=/")
        if path.endswith("/app/version"):
            return respuesta(200, cuerpo="v5.1.0" if call else "v4.6.7")
        assert path.endswith("/app/getDirectoryContent") and request.headers["Cookie"] == "SID=abc"
        folder = request.url.params["dirPath"]
        if not call:
            return respuesta(404)
        return respuesta(200, cuerpo="[]") if exists(folder) else respuesta(missing_status, cuerpo="no está")
    http_falso.responde(atiende)


def _see(folder="/data/uploads/x"):
    return qb.qbit_test_connection("http://qbit", "8080", "admin", "x", folders=[folder])["folders"][folder]


def test_sees_a_folder_that_exists_there(http_falso):
    _qbit_with_folders(http_falso, lambda f: f == "/data/uploads/x")
    assert _see() is True


@pytest.mark.parametrize("always_there,status", [("/", 404), ("C:/", 400)], ids=["linux", "windows"])
def test_does_not_see_a_folder_missing_there(http_falso, always_there, status):
    _qbit_with_folders(http_falso, lambda f: f == always_there, missing_status=status)
    assert _see() is False


def test_before_qbittorrent_5_it_cannot_be_told(http_falso):
    _qbit_with_folders(http_falso, lambda f: True, call=False)
    assert _see() is None


@pytest.mark.parametrize("answer", [respuesta(403), respuesta(200, cuerpo="<html>qui</html>"), respuesta(200, cuerpo="{}")])
def test_a_proxy_that_does_not_let_the_call_through_is_not_a_missing_folder(http_falso, answer):
    def atiende(request):
        return answer if request.url.path.endswith("/getDirectoryContent") else _login("Ok.", cookie="SID=abc")
    http_falso.responde(atiende)
    assert _see() is None


@pytest.fixture
def two_uploads_folders(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder
    roots = [str(tmp_path / "a"), str(tmp_path / "b")]
    for r in roots:
        os.mkdir(r)
    monkeypatch.setattr(upload_folder, "uploads_roots", lambda: roots)
    return roots


def _test_with_folders(http_falso, exists):
    from emuwarez_uploadrr.services.integration_tests import test_qbit_connection
    _qbit_with_folders(http_falso, exists)
    return test_qbit_connection(url="http://qbit:8080", username="u", password="p", qui_proxy_url="")


def test_connection_test_warns_of_the_uploads_folder_not_seen(http_falso, two_uploads_folders):
    """The probe is a real folder: a path that exists in qBittorrent but is another folder doesn't pass."""
    a, b = two_uploads_folders
    r = _test_with_folders(http_falso, lambda f: f in ("/", a, b) or (f.startswith(a + "/") and os.path.isdir(f)))
    assert r["ok"] is True and r["status"] == "uploads_folder_not_seen"
    assert b in r["message"] and a not in r["message"]
    assert r["details"] == {"version": "v5.1.0", "folders_not_seen": [b]}
    assert os.listdir(a) == os.listdir(b) == []


def test_connection_test_says_nothing_when_it_sees_them(http_falso, two_uploads_folders):
    r = _test_with_folders(http_falso, os.path.isdir)
    assert r["ok"] is True and r["status"] == "connected"
    assert [os.listdir(d) for d in two_uploads_folders] == [[], []]


def test_an_uploads_folder_that_cannot_be_written_is_not_asked_about(http_falso, two_uploads_folders, monkeypatch):
    def no(*_a, **_k):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr("emuwarez_uploadrr.services.upload_folder.os.mkdir", no)
    r = _test_with_folders(http_falso, lambda f: f == "/")
    assert r["ok"] is True and r["status"] == "connected"
    assert not any("getDirectoryContent" in str(p.url) for p in http_falso.peticiones)


def test_asks_for_the_resolved_path_and_names_the_configured_one(http_falso, tmp_path, monkeypatch):
    """Uploadrr resolves the path before giving it to qBittorrent."""
    from emuwarez_uploadrr.services import upload_folder
    (tmp_path / "real").mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path / "real")
    monkeypatch.setattr(upload_folder, "uploads_roots", lambda: [str(alias)])
    r = _test_with_folders(http_falso, lambda f: f.startswith(str(tmp_path / "real")) and os.path.isdir(f))
    assert r["status"] == "connected"
    r = _test_with_folders(http_falso, lambda f: f == "/")
    assert r["details"]["folders_not_seen"] == [str(alias)]


def test_probes_are_removed_after_a_failure_and_old_ones_too(http_falso, two_uploads_folders):
    from emuwarez_uploadrr.services.integration_tests import test_qbit_connection
    a, b = two_uploads_folders
    for name, age in ((".prueba-qbit-vieja", 7200), (".prueba-qbit-reciente", 60)):
        os.mkdir(os.path.join(a, name))
        os.utime(os.path.join(a, name), (os.path.getmtime(a) - age,) * 2)
    _fake_qbit(http_falso, respuesta(401))
    assert test_qbit_connection(url="http://qbit:8080", username="u", password="p", qui_proxy_url="")["ok"] is False
    assert (os.listdir(a), os.listdir(b)) == ([".prueba-qbit-reciente"], [])


@pytest.mark.parametrize("maps, not_seen", [
    ("", ["a", "b"]),
    ('"local_path": "{root}", "remote_path": "D:/data"', []),
    # Uploadrr changes only the paths under `local_path`: the other folder is given as it is.
    ('"local_path": "{root}/a", "remote_path": "D:/data"', ["b"]),
    ('"local_path": ["/films", "{root}/b"], "remote_path": ["D:/films", "D:/data"]', ["a"]),
    # Of several that match, only the first counts, and it changes nothing here.
    ('"local_path": ["{root}", "{root}/b"], "remote_path": ["{root}", "D:/data"]', ["a", "b"]),
    ('"local_path": "/films", "remote_path": "D:/films"', ["a", "b"]),
    ('"local_path": "{root}", "remote_path": "{root}/"', ["a", "b"]),
    # With only one of them, the other is Uploadrr's default.
    ('"local_path": "{root}/a"', ["b"]),
    ('"remote_path": "D:/data"', ["a", "b"]),
])
def test_not_asked_about_a_folder_the_users_config_gives_qbittorrent_with_another_path(
        http_falso, isolated_db, two_uploads_folders, tmp_path, maps, not_seen):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.integration_tests import test_qbit_connection
    from emuwarez_uploadrr.services.settings import set_setting
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    set_setting(conn, "uploadrr.path", str(tmp_path))
    set_setting(conn, "qbit.url", "http://qbit:8080")
    (tmp_path / "data").mkdir()
    extra = f", {maps.replace('{root}', str(tmp_path))}" if maps else ""
    (tmp_path / "data" / "config.yaml").write_text(
        f'TORRENT_CLIENTS:\n  qbit: {{"torrent_client": "qbit"{extra}}}\n')
    _qbit_with_folders(http_falso, lambda f: f == "/")
    r = test_qbit_connection(conn=conn)
    assert (r.get("details") or {}).get("folders_not_seen", []) == [str(tmp_path / n) for n in not_seen]
    assert r["status"] == ("uploads_folder_not_seen" if not_seen else "connected")
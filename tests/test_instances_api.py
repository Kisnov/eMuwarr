"""API tests for /api/instances — Phase 11B: edit endpoint, and the
instances.type CHECK-constraint migrations.

Real *arr HTTP calls are always mocked — never real network traffic.
"""
from __future__ import annotations

import sqlite3

from unittest.mock import patch

from emuwarr.database import connect, db_path, init_db
from emuwarr.integrations import radarr, sonarr
from emuwarr.services import instances

# Antes de que el autouse de conftest la sustituya por un OK.
_COMPROBACION_REAL = instances.test_connection_params


def _add_instance(client, auth_headers, *, type="radarr", name="Test", url="http://x:7878", api_key="key123"):
    # The create endpoint verifies the *arr connection before persisting; the
    # conftest autouse fixture defaults that check to OK for these fake URLs.
    resp = client.post(
        "/api/instances",
        json={"type": type, "name": name, "url": url, "api_key": api_key},
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    instances = client.get("/api/instances", headers=auth_headers).json()
    return next(i for i in instances if i["type"] == type and i["name"] == name)


# ---------------------------------------------------------------------------
# Auth guards
# ---------------------------------------------------------------------------

def test_list_requires_auth(client):
    assert client.get("/api/instances").status_code == 401


def test_update_requires_auth(client):
    assert client.put("/api/instances/1", json={"name": "x"}).status_code == 401


def test_create_radarr_and_sonarr_still_work_after_migration(client, auth_headers):
    radarr = _add_instance(client, auth_headers, type="radarr", name="R1")
    sonarr = _add_instance(client, auth_headers, type="sonarr", name="S1")
    assert radarr["type"] == "radarr"
    assert sonarr["type"] == "sonarr"


def test_create_invalid_type_rejected(client, auth_headers):
    resp = client.post(
        "/api/instances",
        json={"type": "jellyfin", "name": "x", "url": "http://x", "api_key": "k"},
        headers=auth_headers,
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Create verifies the *arr connection before persisting — a well-formed but
# unreachable/unauthorized instance must be rejected (400) and NOT created.
# ---------------------------------------------------------------------------

def test_create_rejects_unreachable_instance_and_does_not_persist(client, auth_headers):
    with patch(
        "emuwarr.services.instances.test_connection_params",
        return_value={"ok": False, "error": "401 Unauthorized"},
    ):
        resp = client.post(
            "/api/instances",
            json={"type": "radarr", "name": "Bad One", "url": "http://nope:7878", "api_key": "wrong"},
            headers=auth_headers,
        )
    assert resp.status_code == 400
    assert "401 Unauthorized" in resp.json()["detail"]
    # Nothing was persisted.
    assert client.get("/api/instances", headers=auth_headers).json() == []


def test_create_succeeds_when_connection_ok(client, auth_headers):
    with patch(
        "emuwarr.services.instances.test_connection_params",
        return_value={"ok": True, "version": "5.2.6"},
    ) as mock_test:
        resp = client.post(
            "/api/instances",
            json={"type": "radarr", "name": "Good One", "url": "http://radarr:7878", "api_key": "valid"},
            headers=auth_headers,
        )
    assert resp.status_code == 201
    assert mock_test.called  # the connection was actually verified
    assert len(client.get("/api/instances", headers=auth_headers).json()) == 1


def test_create_duplicate_name_reports_name_error_before_connection_test(client, auth_headers):
    """Name uniqueness is checked before the (expensive) connection test, so a
    duplicate name reports the name error even if the connection would fail."""
    _add_instance(client, auth_headers, type="radarr", name="Dup")
    with patch(
        "emuwarr.services.instances.test_connection_params",
        return_value={"ok": False, "error": "should not be reached"},
    ) as mock_test:
        resp = client.post(
            "/api/instances",
            json={"type": "sonarr", "name": "Dup", "url": "http://x:8989", "api_key": "k"},
            headers=auth_headers,
        )
    assert resp.status_code == 400
    assert "Dup" in resp.json()["detail"]
    assert not mock_test.called  # short-circuited before the connection test


# ---------------------------------------------------------------------------
# La comprobación real, sin el OK por defecto de conftest.
# ---------------------------------------------------------------------------

def test_crear_una_carpeta_que_no_existe_falla_y_no_la_guarda(client, auth_headers, monkeypatch, tmp_path):
    monkeypatch.setattr(instances, "test_connection_params", _COMPROBACION_REAL)
    assert client.put("/api/settings", headers=auth_headers, json={"library_additional_roots": [str(tmp_path)]}).is_success
    resp = client.post("/api/instances", headers=auth_headers,
                       json={"type": "carpeta", "name": "Manual", "url": str(tmp_path / "no-existe"), "api_key": ""})
    assert resp.status_code == 400
    assert "No existe o no se puede leer la carpeta" in resp.json()["detail"]
    assert client.get("/api/instances", headers=auth_headers).json() == []


def test_library_settings_keep_one_path_per_line(client, auth_headers):
    url = "/api/settings"
    roots = {"library_additional_roots": ["/series, especiales", "/archivo"]}
    assert client.put(url, headers=auth_headers, json=roots).json()["library_additional_roots"] == roots["library_additional_roots"]
    for value in ("/series\n/archivo", "/series\r/archivo", "relativa"):
        response = client.put(url, headers=auth_headers, json={"library_additional_roots": [value]})
        assert response.status_code == 422
    assert client.get(url, headers=auth_headers).json()["library_additional_roots"] == roots["library_additional_roots"]


def test_crear_una_carpeta_que_existe_la_guarda(client, auth_headers, monkeypatch, tmp_path):
    monkeypatch.setattr(instances, "test_connection_params", _COMPROBACION_REAL)
    (tmp_path / "videos").mkdir()
    settings = "/api/settings"
    roots = client.get(settings, headers=auth_headers).json()["uploadrr_allowed_roots"]
    folder = {"type": "carpeta", "name": "Manual", "url": str(tmp_path / "videos"), "api_key": ""}
    denied = client.post("/api/instances", headers=auth_headers, json=folder)
    assert denied.status_code == 400
    assert denied.json()["detail"] == "Autoriza esta carpeta en Configuración → Acceso a la biblioteca."
    saved = client.put(settings, headers=auth_headers, json={"library_additional_roots": [str(tmp_path)]})
    assert saved.json()["library_additional_roots"] == [str(tmp_path)]
    assert saved.json()["uploadrr_allowed_roots"] == roots
    resp = client.post("/api/instances", headers=auth_headers,
                       json={"type": "carpeta", "name": "Manual", "url": str(tmp_path / "videos"), "api_key": ""})
    assert resp.status_code == 201, resp.text
    assert [i["type"] for i in client.get("/api/instances", headers=auth_headers).json()] == ["carpeta"]
    cleared = client.put(settings, headers=auth_headers, json={"library_additional_roots": []})
    assert cleared.json()["library_additional_roots"] == []
    assert cleared.json()["uploadrr_allowed_roots"] == roots
    current = client.get("/api/instances", headers=auth_headers).json()[0]
    assert current["name"] == "Manual"
    endpoint = f"/api/instances/{current['id']}"
    edited = client.put(endpoint, headers=auth_headers, json={
        "name": "Paused", "enabled": False, "url": folder["url"],
    })
    assert edited.status_code == 200
    assert edited.json()["enabled"] is False and edited.json()["name"] == "Paused"
    moved = client.put(endpoint, headers=auth_headers, json={"url": str(tmp_path / "other")})
    assert moved.status_code == 400
    assert moved.json()["detail"] == "Autoriza esta carpeta en Configuración → Acceso a la biblioteca."
    for payload in ({"enabled": True}, {"enabled": True, "url": folder["url"]}):
        blocked = client.put(endpoint, headers=auth_headers, json=payload)
        assert blocked.status_code == 400
        assert blocked.json()["detail"] == moved.json()["detail"]
    assert client.get("/api/instances", headers=auth_headers).json()[0]["enabled"] is False
    restored = client.put(settings, headers=auth_headers, json={"library_additional_roots": [str(tmp_path)]})
    assert restored.status_code == 200
    resumed = client.put(endpoint, headers=auth_headers, json={"enabled": True})
    assert resumed.status_code == 200 and resumed.json()["enabled"] is True


def test_la_comprobacion_de_radarr_y_sonarr_normaliza_y_no_filtra_la_clave(monkeypatch):
    recibido = []

    def responde(d):
        recibido.append(d)
        return {"ok": True}
    monkeypatch.setattr(radarr, "radarr_test_connection", responde)
    assert _COMPROBACION_REAL("Radarr", " radarr:7878/ ", " clave ", "R") == {"ok": True}
    assert recibido == [{"url": "http://radarr:7878", "api_key": "clave", "name": "R"}]

    def revienta(d):
        raise RuntimeError(f"fallo con {d['api_key']}")
    monkeypatch.setattr(sonarr, "sonarr_test_connection", revienta)
    resultado = _COMPROBACION_REAL("sonarr", "http://sonarr:8989", "clave")
    assert resultado["ok"] is False and "clave" not in resultado["error"]


# ---------------------------------------------------------------------------
# Global unique instance name (Phase 4B of the 12-part batch) — a name
# already used by *any* instance, regardless of type, is a clean 400, not
# a silent overwrite of the other instance.
# ---------------------------------------------------------------------------

def test_create_rejects_name_already_used_by_different_type(client, auth_headers):
    _add_instance(client, auth_headers, type="radarr", name="Shared Name")
    resp = client.post(
        "/api/instances",
        json={"type": "sonarr", "name": "Shared Name", "url": "http://y:8989", "api_key": "k2"},
        headers=auth_headers,
    )
    assert resp.status_code == 400
    assert "Shared Name" in resp.json()["detail"]


def test_update_rejects_rename_to_name_used_by_different_type(client, auth_headers):
    _add_instance(client, auth_headers, type="radarr", name="Radarr Name")
    sonarr = _add_instance(client, auth_headers, type="sonarr", name="Sonarr Name")
    resp = client.put(
        f"/api/instances/{sonarr['id']}",
        json={"name": "Radarr Name"},
        headers=auth_headers,
    )
    assert resp.status_code == 400
    assert "Radarr Name" in resp.json()["detail"]


def test_update_allows_keeping_its_own_current_name(client, auth_headers):
    inst = _add_instance(client, auth_headers, type="radarr", name="Keep Me")
    resp = client.put(
        f"/api/instances/{inst['id']}",
        json={"name": "Keep Me", "url": "http://new:7878", "api_key": "new-key"},
        headers=auth_headers,
    )
    assert resp.status_code == 200


# ---------------------------------------------------------------------------
# PUT /api/instances/{id} — edit (Phase 11B)
# ---------------------------------------------------------------------------

def test_update_instance_requires_auth_and_returns_404_for_unknown(client, auth_headers):
    resp = client.put("/api/instances/9999", json={"name": "x"}, headers=auth_headers)
    assert resp.status_code == 404


def test_update_instance_name_and_url(client, auth_headers):
    inst = _add_instance(client, auth_headers, name="Original")
    resp = client.put(
        f"/api/instances/{inst['id']}",
        json={"name": "Renamed", "url": "http://newhost:7878", "api_key": "newhost-key"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["name"] == "Renamed"
    assert data["url"] == "http://newhost:7878"
    assert data["id"] == inst["id"]  # same ID preserved, not recreated


def test_update_instance_rejects_invalid_url(client, auth_headers):
    """Editing an instance's URL must reject non-http(s)/garbage values, same
    as creating a new one already did — this endpoint used to only check
    the URL wasn't blank."""
    inst = _add_instance(client, auth_headers, name="Original")
    resp = client.put(
        f"/api/instances/{inst['id']}",
        json={"url": "not a real url"},
        headers=auth_headers,
    )
    assert resp.status_code == 422
    # URL is unchanged in the DB.
    unchanged = client.get("/api/instances", headers=auth_headers).json()
    assert next(i for i in unchanged if i["id"] == inst["id"])["url"] == "http://x:7878"


def test_update_instance_blank_api_key_keeps_existing(client, auth_headers):
    inst = _add_instance(client, auth_headers, api_key="original-secret-key")
    original_masked = inst["api_key_masked"]

    resp = client.put(f"/api/instances/{inst['id']}", json={"name": "Still Original"}, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["api_key_masked"] == original_masked


def test_update_instance_new_api_key_changes_masked_value(client, auth_headers):
    inst = _add_instance(client, auth_headers, api_key="original-secret-key")
    resp = client.put(f"/api/instances/{inst['id']}", json={"api_key": "brand-new-secret-key"}, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["api_key_masked"] != inst["api_key_masked"]


def test_update_instance_can_disable(client, auth_headers):
    inst = _add_instance(client, auth_headers)
    resp = client.put(f"/api/instances/{inst['id']}", json={"enabled": False}, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["enabled"] is False


def test_update_instance_is_4k_and_is_anime(client, auth_headers):
    inst = _add_instance(client, auth_headers, type="radarr", name="R4k")
    resp = client.put(f"/api/instances/{inst['id']}", json={"is_4k": True, "is_anime": True}, headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["is_4k"] is True
    assert data["is_anime"] is True


def test_update_instance_response_never_contains_raw_key(client, auth_headers):
    inst = _add_instance(client, auth_headers)
    secret = "brand-new-super-secret"
    resp = client.put(f"/api/instances/{inst['id']}", json={"api_key": secret}, headers=auth_headers)
    assert secret not in resp.text


def test_update_instance_after_edit_can_be_tested_again(client, auth_headers):
    inst = _add_instance(client, auth_headers, type="radarr", name="R-edit-test")
    client.put(f"/api/instances/{inst['id']}", json={"url": "http://edited-host:7878", "api_key": "edited-key"},
               headers=auth_headers)

    with patch("emuwarr.services.instances.radarr.radarr_test_connection") as mock_test:
        mock_test.return_value = {"ok": True, "version": "5.0.0"}
        resp = client.post(f"/api/instances/{inst['id']}/test", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["ok"] is True


# ---------------------------------------------------------------------------
# instances.type CHECK-constraint migrations (widen for Seerr in 11B, then
# narrow back to radarr/sonarr once Seerr was removed — never had a working
# request sync, see removal notes for this phase)
# ---------------------------------------------------------------------------

def test_migration_narrows_type_check_and_is_idempotent(isolated_db):
    conn = connect(db_path())
    init_db(conn)  # first run performs both rebuilds (widen, then narrow)
    init_db(conn)  # second run must be a no-op, not an error

    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'instances'"
    ).fetchone()
    assert "'seerr'" not in row["sql"]

    # A seerr row can no longer be inserted — CHECK constraint rejects it.
    try:
        conn.execute(
            "INSERT INTO instances (type, name, url, api_key) VALUES ('seerr', 'x', 'http://x', 'k')"
        )
        conn.commit()
        assert False, "expected CHECK constraint violation"
    except sqlite3.IntegrityError:
        pass
    conn.close()


def test_migration_preserves_existing_rows_and_ids(isolated_db):
    conn = connect(db_path())
    init_db(conn)
    cur = conn.execute(
        "INSERT INTO instances (type, name, url, api_key) VALUES ('radarr', 'Preserved', 'http://x', 'k')"
    )
    conn.commit()
    original_id = cur.lastrowid

    # Re-running init_db (and therefore the migration guard) must not touch existing rows.
    init_db(conn)
    row = conn.execute("SELECT * FROM instances WHERE id = ?", (original_id,)).fetchone()
    assert row is not None
    assert row["name"] == "Preserved"
    assert row["id"] == original_id
    conn.close()

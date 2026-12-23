"""Tests for Uploadrr runtime settings API and connection test — Phase 10F."""
from __future__ import annotations



def test_get_settings_returns_uploadrr_defaults(client, auth_headers):
    resp = client.get("/api/settings", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["uploadrr_runtime_type"] == "uploadrr_emu"
    assert data["uploadrr_timeout"] == 7200
    assert data["uploadrr_allowed_roots"] == ["/data"]
    assert data["uploadrr_path"] is None


def test_put_settings_saves_uploadrr_path(client, auth_headers):
    resp = client.put("/api/settings", json={"uploadrr_path": "/opt/Uploadrr"}, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["uploadrr_path"] == "/opt/Uploadrr"

    resp2 = client.get("/api/settings", headers=auth_headers)
    assert resp2.json()["uploadrr_path"] == "/opt/Uploadrr"


def test_put_settings_saves_runtime_type(client, auth_headers):
    resp = client.put("/api/settings", json={"uploadrr_runtime_type": "uploadrr_generic"}, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["uploadrr_runtime_type"] == "uploadrr_generic"


def test_put_settings_invalid_runtime_type_returns_422(client, auth_headers):
    resp = client.put("/api/settings", json={"uploadrr_runtime_type": "not_a_real_runtime"}, headers=auth_headers)
    assert resp.status_code == 422


def test_put_settings_saves_python_path(client, auth_headers):
    resp = client.put("/api/settings", json={"uploadrr_python_path": "/usr/local/bin/python"}, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["uploadrr_python_path"] == "/usr/local/bin/python"


def test_put_settings_saves_timeout(client, auth_headers):
    resp = client.put("/api/settings", json={"uploadrr_timeout": 3600}, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["uploadrr_timeout"] == 3600


def test_put_settings_invalid_timeout_zero_returns_422(client, auth_headers):
    resp = client.put("/api/settings", json={"uploadrr_timeout": 0}, headers=auth_headers)
    assert resp.status_code == 422


def test_put_settings_invalid_timeout_negative_returns_422(client, auth_headers):
    resp = client.put("/api/settings", json={"uploadrr_timeout": -5}, headers=auth_headers)
    assert resp.status_code == 422


def test_put_settings_allowed_roots_as_csv_string_normalized(client, auth_headers):
    resp = client.put(
        "/api/settings",
        json={"uploadrr_allowed_roots": "/data/uploads/emu, /data/media ,"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["uploadrr_allowed_roots"] == ["/data/uploads/emu", "/data/media"]


def test_put_settings_allowed_roots_as_list_normalized(client, auth_headers):
    resp = client.put(
        "/api/settings",
        json={"uploadrr_allowed_roots": ["/data/a", " /data/b ", ""]},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["uploadrr_allowed_roots"] == ["/data/a", "/data/b"]


def test_put_settings_uploadrr_fields_do_not_clobber_other_settings(client, auth_headers):
    client.put("/api/settings", json={"default_release_tag": "MYTAG"}, headers=auth_headers)
    resp = client.put("/api/settings", json={"uploadrr_timeout": 1800}, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["default_release_tag"] == "MYTAG"
    assert resp.json()["uploadrr_timeout"] == 1800

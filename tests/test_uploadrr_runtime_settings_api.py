"""Tests for Uploadrr runtime settings API — Phase 10F."""
from __future__ import annotations



def test_get_settings_returns_uploadrr_defaults(client, auth_headers):
    resp = client.get("/api/settings", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["uploadrr_timeout"] == 7200
    assert data["uploadrr_allowed_roots"] == ["/data"]
    assert not {"uploadrr_path", "uploadrr_python_path"} & set(data)


def test_the_api_cannot_choose_which_program_is_run(client, auth_headers):
    """The path and the Python of Uploadrr come from the environment: a stolen session can't point them elsewhere."""
    from emuwarez_uploadrr.database import db
    from emuwarez_uploadrr.services.uploadrr_contract import get_runtime_settings
    with db() as conn:
        before = get_runtime_settings(conn)
    client.put("/api/settings", json={"uploadrr_path": "/tmp/x", "uploadrr_python_path": "/tmp/y"}, headers=auth_headers)
    with db() as conn:
        assert get_runtime_settings(conn) == before


def test_the_environment_wins_over_a_stored_path(isolated_db, monkeypatch):
    from emuwarez_uploadrr.database import db
    from emuwarez_uploadrr.services.settings import set_setting
    from emuwarez_uploadrr.services.uploadrr_contract import get_runtime_settings
    monkeypatch.delenv("UPLOADRR_PATH", raising=False)
    monkeypatch.delenv("UPLOADRR_PYTHON", raising=False)
    with db() as conn:
        set_setting(conn, "uploadrr.path", "/srv/old")
        runtime = get_runtime_settings(conn)
        assert (runtime["uploadrr_path"], runtime["python_path"]) == ("/srv/old", "/usr/local/bin/python")
        monkeypatch.setenv("UPLOADRR_PATH", "/srv/uploadrr")
        monkeypatch.setenv("UPLOADRR_PYTHON", "/srv/venv/bin/python")
        runtime = get_runtime_settings(conn)
        assert (runtime["uploadrr_path"], runtime["python_path"]) == ("/srv/uploadrr", "/srv/venv/bin/python")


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

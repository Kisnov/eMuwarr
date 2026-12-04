"""The interface language (Ajustes → Configuración → Otros): Spanish by default, saved per install and public on
/api/setup/status so the login and setup screens use it before anyone signs in."""
from __future__ import annotations


def test_spanish_by_default_and_public_before_login(client):
    assert client.get("/api/setup/status").json()["language"] == "es"


def test_saved_and_shown_on_setup_status(client, auth_headers):
    assert client.get("/api/settings", headers=auth_headers).json()["ui_language"] == "es"

    resp = client.put("/api/settings", json={"ui_language": "en"}, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["ui_language"] == "en"
    assert client.get("/api/setup/status").json()["language"] == "en"


def test_unknown_language_is_rejected(client, auth_headers):
    resp = client.put("/api/settings", json={"ui_language": "fr"}, headers=auth_headers)
    assert resp.status_code == 422
    assert client.get("/api/settings", headers=auth_headers).json()["ui_language"] == "es"

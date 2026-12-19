"""The «what's new» pop-up: shown once per update, in the UI language, never on a new install."""
from __future__ import annotations

import sqlite3

import pytest

from emuwarez_uploadrr import i18n
from emuwarez_uploadrr.database import init_db
from emuwarez_uploadrr.services import novedades


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    init_db(c)
    yield c
    c.close()
    i18n.set_language("es")


def test_update_from_before_the_feature_shows_the_running_version(conn):
    est = novedades.estado(conn)
    assert est["pendiente"] and est["versiones"][0]["version"] == novedades.CATALOGO[0][0]


def test_seen_is_not_shown_again(conn):
    novedades.marcar_vista(conn)
    assert novedades.estado(conn)["pendiente"] is False


def test_older_seen_version_lists_only_newer_ones(conn, monkeypatch):
    monkeypatch.setattr(novedades, "__version__", "3.0.0")
    monkeypatch.setattr(novedades, "CATALOGO", [("3.0.0", [("a", "b")]), ("2.9.0", [("c", "d")])])
    novedades.marcar_vista(conn, "2.9.0")
    est = novedades.estado(conn)
    assert [v["version"] for v in est["versiones"]] == ["3.0.0"]


def test_catalog_ahead_of_the_running_version_is_ignored(conn, monkeypatch):
    monkeypatch.setattr(novedades, "CATALOGO", [("99.0.0", [("a", "b")])])
    assert novedades.estado(conn)["pendiente"] is False


def test_texts_follow_the_ui_language(conn):
    i18n.set_language("en")
    assert novedades.estado(conn)["versiones"][0]["entradas"][0]["titulo"] == "Optional AI assistant"



def test_api_requires_auth(client):
    assert client.get("/api/runtime/novedades").status_code == 401
    assert client.post("/api/runtime/novedades/vistas").status_code == 401


def test_api_pending_then_seen(client, auth_headers):
    primero = client.get("/api/runtime/novedades", headers=auth_headers).json()
    assert primero["pendiente"] is True
    assert client.post("/api/runtime/novedades/vistas", headers=auth_headers).status_code == 200
    assert client.get("/api/runtime/novedades", headers=auth_headers).json()["pendiente"] is False

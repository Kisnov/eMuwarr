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
    from emuwarez_uploadrr import __version__
    # Entries of a version not published yet stay hidden: the newest listed one is the running version.
    assert est["pendiente"] and est["versiones"][0]["version"] == __version__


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
    # The 2.9.0 entries, found by version: every release puts its own version first.
    by_version = {v["version"]: v for v in novedades.historial()}
    assert by_version["2.9.0"]["entradas"][0]["titulo"] == "Optional AI assistant"



def test_api_requires_auth(client):
    assert client.get("/api/runtime/novedades").status_code == 401
    assert client.post("/api/runtime/novedades/vistas").status_code == 401


def test_api_pending_then_seen(client, auth_headers):
    primero = client.get("/api/runtime/novedades", headers=auth_headers).json()
    assert primero["pendiente"] is True
    assert client.post("/api/runtime/novedades/vistas", headers=auth_headers).status_code == 200
    assert client.get("/api/runtime/novedades", headers=auth_headers).json()["pendiente"] is False


def test_setup_complete_marks_a_new_install_but_not_a_repeat(conn, monkeypatch):
    from emuwarez_uploadrr.database import set_state
    from emuwarez_uploadrr.web.services import setup_service
    monkeypatch.setattr(setup_service, "get_setup_state",
                        lambda _c: {"admin_configured": True, "tracker_configured": True, "tmdb_configured": True})
    setup_service.setup_complete(conn)               # first completion: a new install has nothing new to read
    assert novedades.estado(conn)["pendiente"] is False
    conn.execute("DELETE FROM app_state WHERE key = ?", (novedades.CLAVE,))
    set_state(conn, "initialized", "true")
    setup_service.setup_complete(conn)               # repeated on an installed app that updated: the notice waits
    assert novedades.estado(conn)["pendiente"] is True


def test_history_lists_every_released_version_and_hides_future_ones(conn, monkeypatch):
    monkeypatch.setattr(novedades, "__version__", "2.9.0")
    monkeypatch.setattr(novedades, "CATALOGO", [("2.10.0", [("x", "y")]), ("2.9.0", [("a", "b")]), ("2.8.0", [("c", "d")])])
    assert [v["version"] for v in novedades.historial()] == ["2.9.0", "2.8.0"]


def test_history_endpoint_ignores_what_was_seen(client, auth_headers):
    client.post("/api/runtime/novedades/vistas", headers=auth_headers)
    datos = client.get("/api/runtime/novedades?todas=true", headers=auth_headers).json()
    assert datos["versiones"] and datos["versiones"][0]["entradas"]


def test_manifest_carries_every_language_and_nothing_for_an_unlisted_version():
    m = novedades.para_manifiesto("2.9.0")
    assert m["es"][0]["titulo"] == "Asistente de IA opcional" and m["en"][0]["titulo"] == "Optional AI assistant"
    assert m["ca"][0]["titulo"] == "Assistent d'IA opcional"
    assert len(m["es"]) == len(m["en"]) == len(m["ca"])
    assert novedades.para_manifiesto("0.0.1") == {}


def test_the_published_highlights_are_neutral_enough_for_the_public_manifest():
    """The manifest is public, like the release note: the script refuses sensitive words (scripts/publicar_version.py)."""
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("publicar_version", Path(__file__).parent.parent / "scripts" / "publicar_version.py")
    pv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pv)
    for version, _ in novedades.CATALOGO:
        for lista in novedades.para_manifiesto(version).values():
            for e in lista:
                assert pv.revisar_nota(f'{e["titulo"]} {e["detalle"]}') == [], (version, e)


def test_the_manifest_script_adds_the_highlights_of_its_version(monkeypatch):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("publicar_version2", Path(__file__).parent.parent / "scripts" / "publicar_version.py")
    pv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pv)
    monkeypatch.setattr(pv, "_git", lambda *a: "c" * 40)
    monkeypatch.setattr(pv, "_leer_version", lambda: "2.9.0")
    assert pv.construir_manifiesto("sha256:x", "Mejoras")["novedades"]["en"][0]["titulo"] == "Optional AI assistant"
    monkeypatch.setattr(pv, "_leer_version", lambda: "0.0.1")
    assert "novedades" not in pv.construir_manifiesto("sha256:x", "Mejoras")

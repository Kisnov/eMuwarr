"""The Requests area in English: readiness notes, match reasons, API messages and the sync notifications."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.i18n import set_language
from emuwarez_uploadrr.services import notification_center as nc
from emuwarez_uploadrr.services import requests as reqs
from emuwarez_uploadrr.services.compatibility import classify_request_match
from emuwarez_uploadrr.services.request_readiness import score_request_candidate
from emuwarez_uploadrr.services.settings import set_setting


@pytest.fixture
def db_conn(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    set_setting(conn, "emu.api_key", "clave")
    return conn


def _en(client, auth_headers):
    client.put("/api/settings", json={"ui_language": "en"}, headers=auth_headers)


def _fila(id_):
    return {"id": id_, "name": f"Petición {id_}", "category_id": 1, "tmdb": id_ + 1000, "status": "unfilled",
            "bounty": "10.00", "created": f"2025-01-{id_:02d}T00:00:00+00:00"}


def _lista_para_subir(conn, id_):
    conn.execute(
        "INSERT INTO library_items (item_type, title, year, tmdb_id, local_status, file_exists, nomenclature_status,"
        " prepared_path) VALUES ('movie', ?, 2020, ?, 'Disponible', 1, 'Correcta', ?)",
        (f"Peli {id_}", str(id_ + 1000), f"/data/prepared/{id_}.mkv"))
    conn.commit()


def _sincroniza(conn, monkeypatch, filas):
    monkeypatch.setattr(reqs.emu, "emu_fetch_all_pages", lambda *a, **kw: (filas, len(filas)))
    return reqs.sync_emu_requests(conn, force=True)


def test_the_api_messages_in_english(client, auth_headers):
    _en(client, auth_headers)
    assert client.get("/api/requests/9999", headers=auth_headers).json()["detail"] == "Request not found"
    assert client.post("/api/requests/9999/mark-reviewed", headers=auth_headers).json()["detail"] == "Request not found"
    assert client.get("/api/requests/9999/readiness", headers=auth_headers).json()["detail"] == \
        "Readiness not calculated for this request"
    assert client.post("/api/requests/9999/readiness/evaluate", headers=auth_headers).json()["detail"] == \
        "Request 9999 not found"
    assert client.post("/api/requests/readiness/refresh", headers=auth_headers).json()["message"] == \
        "Readiness recalculated: 0 requests, 0 errors"


def test_the_throttle_message_in_english(client, auth_headers, monkeypatch):
    _en(client, auth_headers)
    monkeypatch.setattr(reqs, "start_requests_sync_background", lambda force=False: {"status": "throttled", "wait_seconds": 125})
    assert client.post("/api/requests/sync", json={}, headers=auth_headers).json()["message"] == \
        "Requests were updated recently. Available in 2m 5s."
    monkeypatch.setattr(reqs, "start_requests_sync_background", lambda force=False: {"status": "started"})
    assert client.post("/api/requests/sync", json={}, headers=auth_headers).json()["message"] == "Syncing the requests…"


def test_the_sync_summary_in_english(db_conn, monkeypatch):
    set_language("en")
    _sincroniza(db_conn, monkeypatch, [_fila(1)])
    assert reqs.get_request_sync_progress()["message"] == "1 requests imported, 0 matches updated."


def test_match_reasons_in_english():
    req = {"requested_resolution": "1080p", "requested_source": None}
    item = {"resolution": "720p", "source": None, "local_status": "Disponible"}
    set_language("en")
    reasons = classify_request_match(req, item, id_match=True)["reasons"]
    assert reasons == ["Matched by ID (TMDb/IMDb)", "Resolution not satisfied: local=720p < requested=1080p",
                       "No source restriction"]
    set_language("es")
    assert classify_request_match(req, item, title_match=True)["reasons"][:2] == [
        "Coincidencia por título", "Resolución no satisface: local=720p < pedido=1080p"]


def test_readiness_notes_in_english():
    req = {"id": 1, "title": "Dune", "tracker": "emu", "emu_status": "unfilled", "requested_resolution": None,
           "requested_source": None}
    lib = {"id": 1, "item_type": "movie", "title": "Dune", "local_status": "Disponible", "file_exists": 0}
    set_language("en")
    assert score_request_candidate(req, lib)["blockers"] == ["file not found on disk"]
    assert score_request_candidate(dict(req, emu_status="Llena"), lib)["blockers"] == \
        ["request already filled on eMuwarez"]
    set_language("es")
    assert score_request_candidate(req, lib)["blockers"] == ["archivo no encontrado en disco"]


def test_the_new_request_notifications_in_english(db_conn, monkeypatch):
    for i in (2, 3):
        _lista_para_subir(db_conn, i)
    set_language("en")
    _sincroniza(db_conn, monkeypatch, [_fila(1)])   # the base: nothing is new yet
    _sincroniza(db_conn, monkeypatch, [_fila(1), _fila(2)])
    avisos = [n for n in nc.list_notifications(db_conn, limit=50) if n["event_type"] == "request_new_ready"]
    assert [(a["title"], a["body"]) for a in avisos] == [
        ("New requests ready to upload", "There is a new request you can fill now: «Petición 2».")]
    _sincroniza(db_conn, monkeypatch, [_fila(1), _fila(2), _fila(3)])
    matches = [n for n in nc.list_notifications(db_conn, limit=50) if n["event_type"] == "request_match_found"]
    assert {m["title"] for m in matches} == {"Compatible content"}
    assert "You have content that is compatible with this request." in {m["body"] for m in matches}

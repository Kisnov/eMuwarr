"""The trackers and seeding in English: the local catalogue's conclusion, «Subir también a…», qBittorrent's seeding
state and the tracker figures of an upload."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.i18n import set_language
from emuwarez_uploadrr.services import trackers


@pytest.fixture
def db_conn(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    return conn


@pytest.fixture
def english():
    set_language("en")


def _con(*veredictos):
    return [{"veredicto": v, "aporta_audio": False} for v in veredictos]


def test_spanish_output_is_unchanged(db_conn):
    from emuwarez_uploadrr.services.emu_catalog import conclusion_duplicados

    assert conclusion_duplicados(_con("igual", "igual"))["texto"].startswith("Ya hay 2 torrents con tu misma calidad")
    assert trackers.motivo_para_no_subir(db_conn, "otro") == "Tracker desconocido: 'otro'."


def test_the_catalogue_conclusion_in_english(english):
    from emuwarez_uploadrr.services.emu_catalog import conclusion_duplicados, motivo_ya_lo_tiene

    assert conclusion_duplicados(_con("igual", "igual"))["texto"] == (
        "There are already 2 torrents with your same quality: the upload would be a duplicate.")
    assert conclusion_duplicados(_con("peor", None), trackers.MNV)["texto"] == (
        "Your copy is worse than everything compared: Milnueve will probably reject it. Some comparison is missing: "
        "the conclusion is partial.")
    assert motivo_ya_lo_tiene(trackers.NOBS) == "There is already one as good or better on N.O.B.S (local catalogue)."


def test_a_tracker_without_its_key_in_english(english, db_conn):
    from emuwarez_uploadrr.services import also_upload

    assert trackers.motivo_para_no_subir(db_conn, "nobs") == (
        "The N.O.B.S API key is missing: set it in Settings → Other trackers.")
    with pytest.raises(also_upload.AlsoUploadRejected) as rejected:
        also_upload.also_upload(db_conn, [], [])
    assert rejected.value.args[0] == ["Choose at least one upload and one tracker."]


def test_the_seeding_state_in_english(english, db_conn):
    from emuwarez_uploadrr.services import seeding_qbit

    torrent = {"state": "stalledUP", "progress": 1.0, "ratio": 1.5, "uploaded": 0, "num_complete": 3,
               "num_incomplete": 0, "hash": "h"}
    assert seeding_qbit._entrada(1, torrent, "ruta")["etiqueta"] == "Seeding"
    assert seeding_qbit._entrada(1, None, "")["etiqueta"] == "Not found"
    assert seeding_qbit.salud_del_seeding(db_conn)["mensaje"] == "qBittorrent is not configured"
    assert seeding_qbit.completo_en_qbit(db_conn, {"/subidas/Peli.mkv": "eMuwarez"}) == {
        "/subidas/Peli.mkv": "qBittorrent is not configured: cannot check that the eMuwarez torrent is seeded in full."}


def test_the_uploads_api_in_english(client, auth_headers):
    client.put("/api/settings", json={"ui_language": "en"}, headers=auth_headers)
    resp = client.get("/api/uploads/999/tracker-stats", headers=auth_headers)
    assert (resp.status_code, resp.json()["detail"]) == (404, "This upload has no page on eMuwarez")
    resp = client.post("/api/uploads/999/trailer-a-mano", json={"puesto": True}, headers=auth_headers)
    assert (resp.status_code, resp.json()["detail"]["message"]) == (404, "Upload not found.")
    resp = client.post("/api/uploads/999/start", json={"dry_run": False, "start": False, "confirmation": None},
                       headers=auth_headers)
    assert (resp.status_code, resp.json()["detail"]["message"]) == (400, "Blocked")


def test_pending_moderation_follows_a_language_switch_through_the_cache(db_conn, monkeypatch):
    from emuwarez_uploadrr.integrations.base import IntegrationError
    from emuwarez_uploadrr.services import emu_torrent_stats as ets
    from emuwarez_uploadrr.services.settings import set_setting

    def not_there(*args, **kwargs):
        raise IntegrationError("HTTP 404", status=404)

    monkeypatch.setattr(ets, "emu_get_torrent", not_there)
    ets.olvidar_cache()
    set_setting(db_conn, "emu.api_key", "key")
    job = db_conn.execute("INSERT INTO upload_jobs (title, path, status, result_tracker) VALUES "
                          "('Film', '/x', 'completed', 'https://emu-warez.com/torrents/321')").lastrowid
    db_conn.commit()
    assert "pendiente de moderación" in ets.estadisticas_de_la_subida(db_conn, job)["mensaje"]
    set_language("en")
    assert ets.estadisticas_de_la_subida(db_conn, job)["mensaje"].startswith(
        "eMuwarez does not show this torrent yet: it is probably pending moderation")
    ets.olvidar_cache()

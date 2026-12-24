"""Uploads made outside eMuwarr (services/external_uploads.py): each «Tus subidas» row matched to its whole qBittorrent
torrent and to a library item, and where it could also go. Read-only: nothing is written."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time

import pytest

from emuwarez_uploadrr.database import connect, db_path, init_db, set_json_state, set_state
from emuwarez_uploadrr.services import emu_catalog, external_uploads as eu, seeding_qbit
from emuwarez_uploadrr.services.settings import set_setting
from emuwarez_uploadrr.services.tracker_rules import rules_for_upload
from emuwarez_uploadrr.services.trackers import obtener
from emuwarez_uploadrr.services import upload_queue as _uq

_REAL_LAUNCH = _uq._lanzar_trabajo  # kept before any fixture replaces it

GiB = 1024 ** 3


@pytest.fixture
def conn(isolated_db):
    c = connect(db_path())
    init_db(c)
    for prefix in ("emu", "nobs"):
        set_setting(c, f"{prefix}.api_key", "clave")
        set_setting(c, f"{prefix}.username", "GRUPO")
    set_setting(c, "qbit.url", "http://qbit.local:8080")
    _catalog_read(c, "nobs")  # N.O.B.S's catalog was read (and has nothing): its conclusion decides
    c.commit()
    eu._ADOPTING.clear()  # as in a process just started: some tests record an upload without settling it
    eu._PACKS_LINKED = {}
    yield c
    _packs_checked()
    c.close()
    eu._ADOPTING.clear()


def _packs_checked():
    """Waits for the background look at the season packs, if one is running."""
    for thread in threading.enumerate():
        if thread.name == "external-packs":
            thread.join(10)
            assert not thread.is_alive()


def _catalog_read(conn, tracker_id):
    set_state(conn, emu_catalog._clave(emu_catalog.SYNC_COMPLETED_STATE_KEY, obtener(tracker_id)),
              "2026-12-18T00:00:00")


def _read(conn, tracker_id, *uploads):
    """A «Tus subidas» reading of `tracker_id` with these (id, name, size) rows."""
    conn.execute("DELETE FROM emu_mis_torrents WHERE tracker = ?", (tracker_id,))
    conn.executemany("INSERT INTO emu_mis_torrents (tracker, torrent_id, nombre, tamano) VALUES (?, ?, ?, ?)",
                     [(tracker_id, *u) for u in uploads])
    set_json_state(conn, f"{tracker_id}.mis_torrents", {"leido_at": "2026-12-18T10:00:00+00:00", "usuario": "GRUPO"})
    conn.commit()


def _qbit(monkeypatch, *torrents):
    """qBittorrent's list: each torrent as /torrents/info gives it, summarised by seeding_qbit."""
    raw = [{"hash": f"{i:040x}", "state": "stalledUP", "progress": 1.0, "tags": "", **t}
           for i, t in enumerate(torrents, 1)]
    summarised = [seeding_qbit._resumir(t) for t in raw]
    monkeypatch.setattr(seeding_qbit, "_torrents", lambda *a, **k: (summarised, "", time.time()))


def _torrent(path, size, *, tracker="https://emu-warez.com/announce/x", **extra):
    return {"name": str(path).rsplit("/", 1)[-1], "content_path": str(path), "save_path": str(path).rsplit("/", 1)[0],
            "total_size": size, "tracker": tracker, **extra}


def _movie(conn, path, size, *, audio="spa", tmdb="7"):
    conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, path,
                                      size_bytes, audio_languages, tmdb_id, resolution, source, updated_at)
           VALUES ('movie', 'Peli', 'Disponible', 'Sin petición', 'N/A', ?, ?, ?, ?, '1080p', 'WEB-DL',
                   CURRENT_TIMESTAMP)""", (str(path), size, audio, tmdb))
    conn.commit()
    return conn.execute("SELECT MAX(id) FROM library_items").fetchone()[0]


def _file(tmp_path, name="Peli.2020.1080p.WEB-DL.mkv"):
    path = tmp_path / "seed" / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"x")
    return path


def _only(report):
    assert len(report["rows"]) == 1, report["rows"]
    return report["rows"][0]


def test_name_key_ignores_punctuation_case_and_extension():
    assert eu.name_key("Peli (2020) 1080p WEB-DL DD+5.1 H.264-GRUPO") == eu.name_key(
        "peli.2020.1080p.WEB-DL.DD+5.1.H.264-GRUPO.mkv")


def test_upload_matched_by_size_and_tracker_goes_to_the_other_tracker(conn, monkeypatch, tmp_path):
    path = _file(tmp_path)
    item = _movie(conn, path, 3 * GiB)
    _read(conn, "emu", (101, "Peli (2020) 1080p WEB-DL", 3 * GiB))
    _qbit(monkeypatch, _torrent(path, 3 * GiB))

    report = eu.report(conn)
    row = _only(report)
    assert row["state"] == eu.READY and row["item_id"] == item and row["path"] == str(path)
    assert row["url"] == f"{obtener('emu').url}/torrents/101" and row["hash"] == f"{1:040x}"
    assert row["destinations"] == [{"tracker": "nobs", "state": eu.POSSIBLE, "text": None, "search_url": None,
                                    "doubts": []}]
    assert report["ready_by_target"] == {"nobs": 1}
    assert report["sources"][0] == {"tracker": "emu", "name": "eMuwarez", "read_at": "2026-12-18T10:00:00+00:00", "uploads": 1,
                                    "made_with_app": 0, "in_qbit": 1, "matched": 1, "ready": 1}
    assert report["notices"] == ["Aún no se han leído tus subidas de N.O.B.S: lo hace la tarea «Leer tus subidas»."]  # and no «Sin catálogo» one: N.O.B.S's catalog was read
    # Read-only: nothing was written.
    assert conn.execute("SELECT COUNT(*) FROM upload_jobs").fetchone()[0] == 0


def test_the_comment_with_the_upload_page_wins_over_size(conn, monkeypatch, tmp_path):
    a, b = _file(tmp_path, "A.mkv"), _file(tmp_path, "B.mkv")
    _movie(conn, a, GiB)
    _read(conn, "emu", (55, "Otra cosa", GiB))
    _qbit(monkeypatch, _torrent(a, GiB, comment=f"{obtener('emu').url}/torrents/55"), _torrent(b, GiB))
    assert _only(eu.report(conn))["path"] == str(a)


def test_a_torrent_whose_comment_names_another_upload_is_not_taken_by_size_or_name(conn, monkeypatch, tmp_path):
    """The only torrent of that size and name says it is the tracker's upload 56: it is not upload 55's."""
    a = _file(tmp_path, "Peli.2020.1080p.mkv")
    _movie(conn, a, GiB)
    _read(conn, "emu", (55, "Peli 2020 1080p", GiB))
    _qbit(monkeypatch, _torrent(a, GiB, comment=f"{obtener('emu').url}/torrents/56"))
    assert _only(eu.report(conn))["state"] == eu.NO_TORRENT


def test_a_torrent_named_for_another_upload_does_not_hide_one_with_no_known_host(conn, monkeypatch, tmp_path):
    """Upload 56's torrent (its comment says so) is the only one known to be the tracker's: dropping it leaves 55's,
    paused with no tracker qBittorrent knows, which is still found by its size."""
    a, b = _file(tmp_path, "Peli.2020.1080p.mkv"), _file(tmp_path, "Otra.2019.mkv")
    _movie(conn, a, GiB)
    _read(conn, "emu", (55, "Peli 2020 1080p", GiB))
    _qbit(monkeypatch, _torrent(b, GiB, comment=f"{obtener('emu').url}/torrents/56"), _torrent(a, GiB, tracker=""))
    row = _only(eu.report(conn))
    assert row["state"] == eu.READY and row["path"] == str(a)


def test_an_upload_with_no_size_is_ambiguous_when_another_of_that_name_could_own_its_torrent(
        conn, monkeypatch, tmp_path):
    """Upload 101 has no size, 102 has the same name and a size: the torrent found by name may be 102's."""
    a = _file(tmp_path, "Peli.2020.1080p.mkv")
    _movie(conn, a, GiB)
    _read(conn, "emu", (101, "Peli 2020 1080p", None), (102, "Peli 2020 1080p", GiB))
    _qbit(monkeypatch, _torrent(a, GiB))
    rows = {r["torrent_id"]: r for r in eu.report(conn)["rows"]}
    assert rows[101]["state"] == eu.AMBIGUOUS
    # 102's size isn't the torrent's: it can't be 102's, so it is 101's.
    _read(conn, "emu", (101, "Peli 2020 1080p", None), (102, "Peli 2020 1080p", 2 * GiB))
    rows = {r["torrent_id"]: r for r in eu.report(conn)["rows"]}
    assert rows[101]["state"] == eu.READY and rows[101]["path"] == str(a)


def test_an_upload_with_a_size_is_ambiguous_when_another_of_that_name_has_none(conn, monkeypatch, tmp_path):
    """Upload 102 has a size, 101 the same name and none: the torrent of 102's size and name may be 101's."""
    a = _file(tmp_path, "Peli.2020.1080p.mkv")
    _movie(conn, a, GiB)
    _read(conn, "emu", (101, "Peli 2020 1080p", None), (102, "Peli 2020 1080p", GiB))
    _qbit(monkeypatch, _torrent(a, GiB))
    rows = {r["torrent_id"]: r for r in eu.report(conn)["rows"]}
    assert rows[102]["state"] == eu.AMBIGUOUS and rows[102]["path"] is None
    # The upload page in the torrent's comment still says whose it is.
    _qbit(monkeypatch, _torrent(a, GiB, comment=f"{obtener('emu').url}/torrents/102"))
    rows = {r["torrent_id"]: r for r in eu.report(conn)["rows"]}
    assert rows[102]["state"] == eu.READY and rows[102]["path"] == str(a)
    # A torrent of that size under another name can't be the one with no size's (it is found by name only).
    other = _file(tmp_path, "Otro.Nombre.mkv")
    _qbit(monkeypatch, _torrent(other, GiB))
    rows = {r["torrent_id"]: r for r in eu.report(conn)["rows"]}
    assert rows[102]["path"] == str(other) and rows[102]["state"] != eu.AMBIGUOUS


def test_content_seeded_through_a_symlink_outside_the_uploads_folder_is_not_offered(conn, monkeypatch, tmp_path):
    """The launch refuses a symlink outside the uploads folder (consultas): the report says so instead of offering it."""
    real = _file(tmp_path, "Real.mkv")
    link = tmp_path / "seed" / "Peli.2020.1080p.WEB-DL.mkv"
    link.symlink_to(real)
    _movie(conn, link, GiB)
    _read(conn, "emu", (1, "Peli 2020 1080p WEB-DL", GiB))
    _qbit(monkeypatch, _torrent(link, GiB))
    row = _only(eu.report(conn))
    assert row["state"] == eu.UNREACHABLE and "enlace simbólico" in row["reason"]


def test_several_torrents_of_that_size_narrow_by_name_or_are_ambiguous(conn, monkeypatch, tmp_path):
    a, b = _file(tmp_path, "Peli.2020.1080p.mkv"), _file(tmp_path, "Otra.2019.mkv")
    _movie(conn, a, GiB)
    _read(conn, "emu", (1, "Peli 2020 1080p", GiB))
    _qbit(monkeypatch, _torrent(a, GiB), _torrent(b, GiB))
    assert _only(eu.report(conn))["path"] == str(a)

    _read(conn, "emu", (1, "Un nombre distinto", GiB))
    row = _only(eu.report(conn))
    assert row["state"] == eu.AMBIGUOUS and row["path"] is None


def test_another_trackers_torrent_of_that_size_does_not_count(conn, monkeypatch, tmp_path):
    path = _file(tmp_path)
    _movie(conn, path, GiB)
    _read(conn, "emu", (1, "Peli", GiB))
    _qbit(monkeypatch, _torrent(path, GiB, tracker=f"{obtener('nobs').url}/announce/x"))
    assert _only(eu.report(conn))["state"] == eu.NO_TORRENT


def test_incomplete_unreachable_and_no_item(conn, monkeypatch, tmp_path):
    path = _file(tmp_path)
    _read(conn, "emu", (1, "Peli", GiB))
    _qbit(monkeypatch, _torrent(path, GiB, state="downloading", progress=0.5))
    row = _only(eu.report(conn))
    status = seeding_qbit.estado_de(seeding_qbit._resumir({"state": "downloading", "progress": 0.5}))[1]
    assert row["state"] == eu.INCOMPLETE
    assert row["reason"] == f"Su torrent no está entero en qBittorrent ({status.lower()}, 50 %)."

    _qbit(monkeypatch, _torrent("/qbit/only/sees/Peli.mkv", GiB))
    row = _only(eu.report(conn))
    assert row["state"] == eu.UNREACHABLE
    assert row["reason"] == "qBittorrent lo siembra desde /qbit/only/sees/Peli.mkv, y eMuwarr no lo ve en esa ruta."

    _qbit(monkeypatch, _torrent(path, GiB))  # no library item of that path or size
    assert _only(eu.report(conn))["state"] == eu.NO_ITEM


def test_item_by_path_even_with_another_size_and_two_of_a_size_is_no_item(conn, monkeypatch, tmp_path):
    path = _file(tmp_path)
    item = _movie(conn, path, 5)  # the library's size is stale: the path decides
    _read(conn, "emu", (1, "Peli", GiB))
    _qbit(monkeypatch, _torrent(path, GiB))
    assert _only(eu.report(conn))["item_id"] == item

    conn.execute("UPDATE library_items SET path = '/elsewhere/a.mkv', size_bytes = ?", (GiB,))
    _movie(conn, "/elsewhere/b.mkv", GiB)
    conn.commit()
    assert _only(eu.report(conn))["state"] == eu.NO_ITEM  # two items of that size: not guessed


def test_uploads_made_with_emuwarr_are_counted_not_listed(conn, monkeypatch, tmp_path):
    path = _file(tmp_path)
    item = _movie(conn, path, GiB)
    conn.execute("INSERT INTO upload_jobs (library_item_id, title, path, status, stage, tracker, result_torrent_id, "
                 "created_at, updated_at) VALUES (?, 'X', '', 'completed', 'completed', 'emu', '9', "
                 "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)", (item,))
    conn.commit()
    _read(conn, "emu", (9, "Peli", GiB))
    _qbit(monkeypatch, _torrent(path, GiB))
    report = eu.report(conn)
    assert report["rows"] == [] and report["sources"][0]["made_with_app"] == 1


def test_already_on_the_target(conn, monkeypatch, tmp_path):
    path = _file(tmp_path)
    _movie(conn, path, GiB)
    _read(conn, "emu", (1, "Peli", GiB))
    # qBittorrent seeds the same file for N.O.B.S too.
    _qbit(monkeypatch, _torrent(path, GiB),
          {**_torrent(path, GiB, tracker=f"{obtener('nobs').url}/announce/x"), "hash": "f" * 40})
    row = _only(eu.report(conn))
    assert row["state"] == eu.NOWHERE and row["destinations"][0]["state"] == eu.ALREADY

    # One of your N.O.B.S uploads of that size but another name is not it: the catalog decides.
    _qbit(monkeypatch, _torrent(path, GiB))
    _read(conn, "nobs", (77, "Otra cosa", GiB))
    rows = {r["source"]: r for r in eu.report(conn)["rows"]}
    assert rows["emu"]["state"] == eu.READY and rows["emu"]["destinations"][0]["state"] == eu.POSSIBLE

    # Or your N.O.B.S uploads have one of that size and name.
    _read(conn, "nobs", (77, "Peli", GiB))
    rows = {r["source"]: r for r in eu.report(conn)["rows"]}
    assert rows["emu"]["destinations"][0]["state"] == eu.ALREADY
    # Which works the other way round too: the N.O.B.S upload is on eMuwarez already.
    assert rows["nobs"]["state"] == eu.NO_TORRENT  # its torrent announces to eMuwarez


def test_catalog_and_rules_decide_the_destination(conn, monkeypatch, tmp_path):
    path = _file(tmp_path)
    item = _movie(conn, path, GiB)
    _read(conn, "emu", (1, "Peli", GiB))
    _qbit(monkeypatch, _torrent(path, GiB))
    conn.execute("INSERT INTO emu_catalog (tracker, category, tmdb_id, resolution, source, name) "
                 "VALUES ('nobs', 'Películas', '7', '1080p', 'WEB-DL', 'Peli 1080p WEB-DL')")
    set_state(conn, emu_catalog._clave(emu_catalog.SYNC_COMPLETED_STATE_KEY, obtener("nobs")), "2026-12-18T00:00:00")
    conn.commit()
    row = _only(eu.report(conn))
    assert row["state"] == eu.NOWHERE
    assert row["destinations"][0] == {"tracker": "nobs", "state": eu.HAS_IT, "search_url": None, "doubts": [],
                                      "text": emu_catalog.motivo_ya_lo_tiene(obtener("nobs"))}

    conn.execute("DELETE FROM emu_catalog")
    conn.execute("UPDATE library_items SET audio_languages = 'eng' WHERE id = ?", (item,))
    conn.commit()
    destination = _only(eu.report(conn))["destinations"][0]
    reason = rules_for_upload(conn, dict(conn.execute("SELECT * FROM library_items WHERE id = ?", (item,)).fetchone()),
                              "nobs", read_file=False).motivo
    assert reason and destination == {"tracker": "nobs", "state": eu.REFUSED, "search_url": None, "doubts": [],
                                       "text": reason if "N.O.B.S" in reason else f"No va a N.O.B.S: {reason}"}


def test_a_season_pack_folder_matches_its_season_with_small_extras(conn, monkeypatch, tmp_path):
    conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, "
                 "updated_at) VALUES ('series', 'Serie', 'Disponible', 'Sin petición', 'N/A', CURRENT_TIMESTAMP)")
    series = conn.execute("SELECT MAX(id) FROM library_items").fetchone()[0]
    conn.execute("INSERT INTO library_items (item_type, title, parent_id, season_number, local_status, request_status, "
                 "nomenclature_status, updated_at) VALUES ('season', 'Serie', ?, 1, 'Disponible', 'Sin petición', "
                 "'N/A', CURRENT_TIMESTAMP)", (series,))
    season = conn.execute("SELECT MAX(id) FROM library_items").fetchone()[0]
    for n in (1, 2):
        conn.execute("INSERT INTO library_items (item_type, title, parent_id, season_number, episode_number, path, "
                     "size_bytes, audio_languages, local_status, request_status, nomenclature_status, updated_at) "
                     "VALUES ('episode', 'Serie', ?, 1, ?, ?, ?, 'spa', 'Disponible', 'Sin petición', 'N/A', "
                     "CURRENT_TIMESTAMP)", (season, n, f"/tv/Serie/Season 1/S01E0{n}.mkv", GiB))
    conn.commit()
    pack = tmp_path / "seed" / "Serie.S01.1080p.WEB-DL"
    pack.mkdir(parents=True)
    _read(conn, "emu", (3, "Serie S01 1080p WEB-DL", 2 * GiB + 4096))
    _qbit(monkeypatch, _torrent(pack, 2 * GiB + 4096))  # the episodes and an .nfo
    row = _only(eu.report(conn))
    assert row["item_id"] == season and row["item_type"] == "season"
    # Matched only by size and name, the folder may hold another copy: the advice is to check it, not «possible».
    assert row["state"] == eu.READY and row["destinations"] == [{
        "tracker": "nobs", "state": eu.REVIEW,
        "text": "Reconocida solo por el tamaño y el nombre: comprueba que es el mismo release que el de la biblioteca.",
        "search_url": None, "doubts": ["guessed"]}]
    assert row["library_path"] == "/tv/Serie/Season 1"  # what to compare it with


def test_a_season_pack_of_the_librarys_own_files_is_not_to_review(conn, monkeypatch, tmp_path):
    """Another folder with hardlinks of every episode, under other names, is that season: nothing to check. With one
    of them a copy (or missing), it may be another release. The report never lists the folder itself: it takes the last
    look's answer and has another taken in the background, which tells the open view only when something changed. A
    send looks for itself."""
    from emuwarez_uploadrr.services import events
    told, looked = [], []
    is_linked = eu._is_linked
    monkeypatch.setattr(events, "publish", lambda kind, data=None: told.append(kind))
    monkeypatch.setattr(eu, "_is_linked",
                        lambda pack: looked.append(threading.current_thread().name) or is_linked(pack))
    library, pack = tmp_path / "tv" / "Serie" / "Season 1", tmp_path / "seed" / "Serie.S01.1080p.WEB-DL"
    library.mkdir(parents=True)
    pack.mkdir(parents=True)
    for n in (1, 2):
        (library / f"Serie - S01E0{n}.mkv").write_bytes(b"x")
        os.link(library / f"Serie - S01E0{n}.mkv", pack / f"Serie.S01E0{n}.1080p.WEB-DL-GRUPO.mkv")
    (pack / "Serie.nfo").write_bytes(b"info")
    season = _season(conn, *(str(library / f"Serie - S01E0{n}.mkv") for n in (1, 2)))
    _read(conn, "emu", (3, "Serie S01 1080p WEB-DL", 2 * GiB + 4096))
    _qbit(monkeypatch, _torrent(pack, 2 * GiB + 4096))
    row = _only(eu.report(conn))  # never looked at yet
    assert not row["linked"] and [d["state"] for d in row["destinations"]] == [eu.REVIEW]
    _packs_checked()
    assert told == ["subidas-externas"]
    row = _only(eu.report(conn))
    assert row["item_id"] == season and row["linked"] and row["library_path"] is None
    assert [d["state"] for d in row["destinations"]] == [eu.POSSIBLE]
    _packs_checked()
    assert told == ["subidas-externas"]  # nothing new: the view isn't told, so it doesn't read again
    assert looked == ["external-packs"] * 2

    second = pack / "Serie.S01E02.1080p.WEB-DL-GRUPO.mkv"
    second.unlink()
    second.write_bytes(b"x")  # a copy of its own
    row = _only(eu.report(conn, only={("emu", 3)}))
    assert not row["linked"] and looked[2:] == [threading.current_thread().name]  # a send, there and then
    assert _only(eu.report(conn))["linked"]  # the last look's answer…
    _packs_checked()
    assert told == ["subidas-externas"] * 2  # …until the one it started
    row = _only(eu.report(conn))
    assert not row["linked"] and [d["state"] for d in row["destinations"]] == [eu.REVIEW]
    assert row["library_path"] == str(library)


def test_one_to_review_links_to_the_trackers_search_with_its_title(conn, monkeypatch, tmp_path):
    """No catalog read: the user looks by hand, by the title (a season's, its series'). The row has its poster too."""
    conn.execute("DELETE FROM app_state")
    path = _file(tmp_path)
    item = _movie(conn, path, 3 * GiB)
    conn.execute("UPDATE library_items SET title = 'Peli & más', year = 2020, poster_url = '/p.jpg' WHERE id = ?", (item,))
    _read(conn, "emu", (101, "Peli (2020) 1080p WEB-DL", 3 * GiB))
    _qbit(monkeypatch, _torrent(path, 3 * GiB))
    row = _only(eu.report(conn))
    assert row["destinations"] == [{
        "tracker": "nobs", "state": eu.REVIEW, "text": "No se sabe si N.O.B.S ya la tiene: búscala antes de subirla.",
        "search_url": f"{obtener('nobs').url.rstrip('/')}/torrents?name=Peli+%26+m%C3%A1s", "doubts": ["no_catalog"]}]
    assert (row["item_year"], row["poster_url"]) == (2020, "/p.jpg")


def test_an_episode_matched_by_size_says_both_doubts_and_is_searched_by_its_series(conn, monkeypatch, tmp_path):
    """An episode hangs from its season: the search goes up to the series, whose name the releases carry. No catalog
    read and another file than the library's are two things to check, with the two paths to compare."""
    conn.execute("DELETE FROM app_state")
    library, seeded = _file(tmp_path, "Serie S01E01.mkv"), _file(tmp_path, "Serie.S01E01.1080p.mkv")
    _season(conn, str(library))
    conn.execute("UPDATE library_items SET title = 'Mi serie' WHERE item_type = 'series'")
    conn.execute("UPDATE library_items SET title = 'Serie S01E01 - Piloto' WHERE item_type = 'episode'")
    _read(conn, "emu", (101, "Serie S01E01 1080p WEB-DL", GiB))
    _qbit(monkeypatch, _torrent(seeded, GiB))
    row = _only(eu.report(conn))
    destination = row["destinations"][0]
    assert destination["state"] == eu.REVIEW and destination["search_url"].endswith("/torrents?name=Mi+serie")
    assert destination["text"] == f"No se sabe si N.O.B.S ya la tiene: búscala antes de subirla. {eu.GUESSED_FILE}"
    assert row["library_path"] == str(library)


def test_without_qbittorrent_or_readings(conn, monkeypatch):
    monkeypatch.setattr(seeding_qbit, "_torrents", lambda *a, **k: (None, "sin conexión", time.time()))
    _read(conn, "emu", (1, "Peli", GiB))
    report = eu.report(conn)
    assert report["qbit_available"] is False and report["message"] == "sin conexión" and report["rows"] == []

    conn.execute("DELETE FROM app_state")
    conn.commit()
    _qbit(monkeypatch)
    report = eu.report(conn)
    assert report["qbit_available"] is True and report["rows"] == []
    assert any("N.O.B.S" in n for n in report["notices"])


def test_two_thousand_uploads_read_the_database_a_bounded_number_of_times(conn, monkeypatch, tmp_path):
    """At scale: one query for each list (uploads, torrents, library, jobs, items in chunks), plus a few per matched
    item for its destination (catalog and rules, cached per item and tracker), never one per torrent or upload."""
    n = 2000
    seed = tmp_path / "seed"
    seed.mkdir()
    torrents, uploads = [], []
    for i in range(n):
        path = seed / f"Peli.{i}.mkv"
        path.write_bytes(b"")
        size = GiB + i
        _movie(conn, path, size, tmdb=str(i))
        torrents.append(_torrent(path, size))
        uploads.append((i + 1, f"Peli {i}", size))
    _read(conn, "emu", *uploads)
    _qbit(monkeypatch, *torrents)
    queries = []
    conn.set_trace_callback(queries.append)
    started = time.monotonic()
    report = eu.report(conn)
    elapsed = time.monotonic() - started
    conn.set_trace_callback(None)
    assert report["sources"][0]["ready"] == n and report["ready_by_target"] == {"nobs": n}
    per_item = (len(queries) - 50) / n
    assert per_item < 8, per_item
    assert elapsed < 20, elapsed


def test_endpoint_needs_a_session_and_gives_the_report(client, auth_headers, monkeypatch, tmp_path):
    assert client.get("/api/uploads/externas").status_code == 401
    c = connect(db_path())
    for prefix in ("emu", "nobs"):
        set_setting(c, f"{prefix}.api_key", "clave")
        set_setting(c, f"{prefix}.username", "GRUPO")
    set_setting(c, "qbit.url", "http://qbit.local:8080")
    c.commit()
    path = _file(tmp_path)
    _movie(c, path, GiB)
    _read(c, "emu", (1, "Peli", GiB))
    c.close()
    _qbit(monkeypatch, _torrent(path, GiB))
    body = client.get("/api/uploads/externas", headers=auth_headers).json()
    assert body["targets"][0]["id"] == "emu" and "nombre" in body["targets"][0]
    assert body["rows"][0]["state"] == "ready" and body["rows"][0]["destinations"][0]["tracker"] == "nobs"
    assert body["sources"][0]["name"] == "eMuwarez" and body["ready_by_target"] == {"nobs": 1}


def test_a_folder_matched_by_size_needs_the_year_in_its_name(conn, monkeypatch, tmp_path):
    """A size window alone would take whatever title falls in it: the movie's year must be in the folder's name."""
    conn.execute("INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status, "
                 "path, size_bytes, audio_languages, updated_at) VALUES ('movie', 'Otra', 2019, 'Disponible', "
                 "'Sin petición', 'N/A', '/movies/Otra (2019)/Otra.mkv', ?, 'spa', CURRENT_TIMESTAMP)", (GiB,))
    conn.commit()
    other = conn.execute("SELECT MAX(id) FROM library_items").fetchone()[0]
    for name, expected in (("Peli.2021.1080p", None), ("Otra.2019.1080p", other), ("Otra.20190.1080p", None)):
        folder = tmp_path / "seed" / name
        folder.mkdir(parents=True)
        _read(conn, "emu", (1, name, GiB + 1024))
        _qbit(monkeypatch, _torrent(folder, GiB + 1024))
        assert _only(eu.report(conn))["item_id"] == expected, name


def test_big_season_packs_do_not_read_each_episode(conn, monkeypatch, tmp_path):
    """An anime pack has 1,000+ episodes: its destinations read them in one go, not one proposal per episode."""
    torrents, uploads = [], []
    for s in range(3):
        conn.execute("INSERT INTO library_items (item_type, title, tvdb_id, local_status, request_status, "
                     "nomenclature_status, updated_at) VALUES ('series', 'Anime', ?, 'Disponible', 'Sin petición', "
                     "'N/A', CURRENT_TIMESTAMP)", (str(s),))
        series = conn.execute("SELECT MAX(id) FROM library_items").fetchone()[0]
        conn.execute("INSERT INTO library_items (item_type, title, parent_id, season_number, local_status, "
                     "request_status, nomenclature_status, updated_at) VALUES ('season', 'Anime', ?, 1, 'Disponible', "
                     "'Sin petición', 'N/A', CURRENT_TIMESTAMP)", (series,))
        season = conn.execute("SELECT MAX(id) FROM library_items").fetchone()[0]
        folder = tmp_path / "seed" / f"Anime{s}.S01"
        folder.mkdir(parents=True)
        conn.executemany("INSERT INTO library_items (item_type, title, parent_id, season_number, episode_number, path, "
                         "size_bytes, audio_languages, local_status, request_status, nomenclature_status, updated_at) "
                         "VALUES ('episode', 'Anime', ?, 1, ?, ?, 1000, 'spa', 'Disponible', 'Sin petición', 'N/A', "
                         "CURRENT_TIMESTAMP)", [(season, e, f"{folder}/E{e}.mkv") for e in range(500)])
        torrents.append(_torrent(folder, 500 * 1000))
        uploads.append((s + 1, f"Anime{s} S01", 500 * 1000))
    conn.commit()
    _read(conn, "emu", *uploads)
    _qbit(monkeypatch, *torrents)
    queries = []
    conn.set_trace_callback(queries.append)
    report = eu.report(conn)
    conn.set_trace_callback(None)
    assert [r["item_type"] for r in report["rows"]] == ["season"] * 3
    assert len(queries) < 200, len(queries)


def _job(conn, item, status, torrent_id=None, tracker="nobs"):
    conn.execute("INSERT INTO upload_jobs (library_item_id, title, path, status, stage, tracker, result_torrent_id, "
                 "created_at, updated_at) VALUES (?, 'X', '', ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                 (item, status, status, tracker, torrent_id))
    conn.commit()


def test_a_failed_or_cancelled_upload_to_the_target_does_not_take_it(conn, monkeypatch, tmp_path):
    path = _file(tmp_path)
    item = _movie(conn, path, GiB)
    _read(conn, "emu", (1, "Peli", GiB))
    _qbit(monkeypatch, _torrent(path, GiB))
    _job(conn, item, "failed")
    _job(conn, item, "cancelled")
    assert _only(eu.report(conn))["destinations"][0]["state"] == eu.POSSIBLE

    _job(conn, item, "failed", torrent_id="55")  # it failed after the tracker took it
    assert _only(eu.report(conn))["destinations"][0]["state"] == eu.ALREADY
    conn.execute("DELETE FROM upload_jobs")
    _job(conn, item, "queued")
    assert _only(eu.report(conn))["destinations"][0]["state"] == eu.ALREADY


def _season(conn, *episodes):
    conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, "
                 "updated_at) VALUES ('series', 'Serie', 'Disponible', 'Sin petición', 'N/A', CURRENT_TIMESTAMP)")
    series = conn.execute("SELECT MAX(id) FROM library_items").fetchone()[0]
    conn.execute("INSERT INTO library_items (item_type, title, parent_id, season_number, local_status, request_status, "
                 "nomenclature_status, updated_at) VALUES ('season', 'Serie', ?, 1, 'Disponible', 'Sin petición', "
                 "'N/A', CURRENT_TIMESTAMP)", (series,))
    season = conn.execute("SELECT MAX(id) FROM library_items").fetchone()[0]
    conn.executemany("INSERT INTO library_items (item_type, title, parent_id, season_number, episode_number, path, "
                     "size_bytes, audio_languages, local_status, request_status, nomenclature_status, updated_at) "
                     "VALUES ('episode', 'Serie', ?, 1, ?, ?, ?, 'spa', 'Disponible', 'Sin petición', 'N/A', "
                     "CURRENT_TIMESTAMP)", [(season, n, p, GiB) for n, p in enumerate(episodes, 1)])
    conn.commit()
    return season


def test_a_folder_the_library_knows_must_hold_the_whole_season(conn, monkeypatch, tmp_path):
    """The library's own folder, seeded with episodes missing (or extra), is not that season's pack."""
    folder = tmp_path / "seed" / "Serie.S01"
    folder.mkdir(parents=True)
    season = _season(conn, *(f"{folder}/S01E0{n}.mkv" for n in (1, 2, 3)))
    _read(conn, "emu", (3, "Serie S01", 3 * GiB + 4096))
    _qbit(monkeypatch, _torrent(folder, 3 * GiB + 4096))
    row = _only(eu.report(conn))
    assert row["item_id"] == season and row["destinations"][0]["state"] == eu.POSSIBLE  # its own folder: no doubt
    for size in (2 * GiB, 4 * GiB):  # one missing, one more than the library has
        _read(conn, "emu", (3, "Serie S01", size))
        _qbit(monkeypatch, _torrent(folder, size))
        assert _only(eu.report(conn))["state"] == eu.NO_ITEM, size


def test_a_full_disc_root_is_its_movie(conn, monkeypatch, tmp_path):
    """A Blu-ray folder torrent holds menus and other streams the library's size doesn't count: its root decides."""
    disc = tmp_path / "seed" / "Peli.2020.COMPLETE.BLURAY"
    (disc / "BDMV" / "STREAM").mkdir(parents=True)
    item = _movie(conn, disc / "BDMV" / "STREAM" / "00800.m2ts", 20 * GiB)
    _read(conn, "emu", (1, "Peli 2020 COMPLETE BLURAY", 40 * GiB))
    _qbit(monkeypatch, _torrent(disc, 40 * GiB))
    assert _only(eu.report(conn))["item_id"] == item


def test_total_size_does_not_fall_back_to_the_selected_size():
    """`size` is only the files chosen for download: a torrent without `total_size` has an unknown size, not that."""
    assert seeding_qbit._resumir({"hash": "a" * 40, "size": 5})["total_size"] == 0
    assert seeding_qbit._resumir({"hash": "a" * 40, "size": 5, "total_size": 9})["total_size"] == 9


def test_a_target_whose_catalog_was_never_read_is_to_review(conn, monkeypatch, tmp_path):
    """Without its catalog nobody knows whether the target has it already: not «possible»."""
    conn.execute("DELETE FROM app_state WHERE key = ?",
                 (emu_catalog._clave(emu_catalog.SYNC_COMPLETED_STATE_KEY, obtener("nobs")),))
    conn.commit()
    path = _file(tmp_path)
    _movie(conn, path, GiB)
    _read(conn, "emu", (1, "Peli", GiB))
    _qbit(monkeypatch, _torrent(path, GiB))
    report = eu.report(conn)
    assert _only(report)["destinations"] == [{"tracker": "nobs", "state": eu.REVIEW,
                                             "text": "No se sabe si N.O.B.S ya la tiene: búscala antes de subirla.",
                                             "search_url": f"{obtener('nobs').url.rstrip('/')}/torrents?name=Peli",
                                             "doubts": ["no_catalog"]}]
    assert report["notices"] == ["Aún no se han leído tus subidas de N.O.B.S: lo hace la tarea «Leer tus subidas».",
                                 "Sin catálogo local de N.O.B.S: no se ha mirado si ya lo tiene."]


def test_several_library_items_for_one_file_say_so(conn, monkeypatch, tmp_path):
    path = _file(tmp_path)
    _movie(conn, "/elsewhere/a.mkv", GiB)
    _movie(conn, "/elsewhere/b.mkv", GiB)
    _read(conn, "emu", (1, "Peli", GiB))
    _qbit(monkeypatch, _torrent(path, GiB))
    row = _only(eu.report(conn))
    assert row["state"] == eu.NO_ITEM and row["item_id"] is None
    assert row["reason"] == "Varios elementos de la biblioteca casan con este fichero: no se adivina cuál es."


def test_season_destinations_read_no_video(conn, monkeypatch, tmp_path):
    """The report promises the library's languages: a season's episodes are never handed to MediaInfo."""
    from emuwarez_uploadrr.services import media_info_service

    def no_read(*_a, **_k):
        raise AssertionError("the report read a video")
    monkeypatch.setattr(media_info_service, "read_media_info_summary", no_read)
    folder = tmp_path / "seed" / "Serie.S01"
    folder.mkdir(parents=True)
    for n in (1, 2):
        (folder / f"S01E0{n}.mkv").write_bytes(b"x")
    season = _season(conn, *(f"{folder}/S01E0{n}.mkv" for n in (1, 2)))
    _read(conn, "emu", (3, "Serie S01", 2 * GiB))
    _qbit(monkeypatch, _torrent(folder, 2 * GiB))
    row = _only(eu.report(conn))
    assert row["item_id"] == season and row["destinations"][0]["state"] == eu.POSSIBLE


# --- «Subir también a…» from the report: adoption and the batch --------------------------------------------------------

@pytest.fixture
def enqueue(conn, monkeypatch, tmp_path):
    """Allowed roots that hold the test files, jobs that are created but don't start, and MKVs whose audio is Spanish."""
    import json

    from emuwarez_uploadrr.services import mkv_remux, upload_queue
    set_setting(conn, "uploadrr.allowed_roots", json.dumps([str(tmp_path)]))
    conn.commit()
    monkeypatch.setattr(upload_queue, "_lanzar_trabajo", lambda job_id: None)
    monkeypatch.setattr(mkv_remux, "check_mkvmerge_available", lambda: {"available": True, "path": "mkvmerge"})
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda path: {"ok": True, "data": {"tracks": [
        {"id": 0, "type": "audio", "properties": {"language": "spa"}}]}})


def _jobs(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM upload_jobs ORDER BY id")]


def _ready(conn, monkeypatch, tmp_path, torrent_id=101, name="Peli.2020.1080p.WEB-DL.mkv"):
    path = _file(tmp_path, name)
    item = _movie(conn, path, 3 * GiB)
    _read(conn, "emu", (torrent_id, "Peli (2020) 1080p WEB-DL", 3 * GiB))
    _qbit(monkeypatch, _torrent(path, 3 * GiB))
    return item, path


def test_a_chosen_upload_is_recorded_once_and_goes_to_the_other_tracker(conn, monkeypatch, tmp_path, enqueue):
    item, path = _ready(conn, monkeypatch, tmp_path)

    out = eu.also_upload(conn, [("emu", 101)], ["nobs"])

    source, copy = _jobs(conn)
    assert (source["status"], source["tracker"], source["result_torrent_id"], source["library_item_id"]) == (
        "completed", "emu", "101", item)
    # Its file is qBittorrent's content where it is: nothing linked or moved.
    assert source["prepared_path"] == str(path) and source["adoptada_qbit_hash"] == f"{1:040x}"
    assert source["result_url"] == f"{obtener('emu').url}/torrents/101"
    assert (copy["status"], copy["tracker"], copy["copia_de_job_id"]) == ("queued", "nobs", source["id"])
    assert out["encolados"] == 1 and out["saltados"] == 0 and out["lote_id"] is None
    assert out["resultados"] == [{"source": "emu", "torrent_id": 101, "tracker": "nobs", "status": "queued",
                                  "job_id": source["id"], "nuevo_job_id": copy["id"], "motivo": None}]
    logs = [r[0] for r in conn.execute("SELECT message FROM upload_job_logs WHERE upload_job_id = ?", (source["id"],))]
    assert len(logs) == 1 and "fuera de eMuwarr" in logs[0]

    # Chosen again (a stale report): nothing new, it is in Subidas now, where «Subir también a…» takes it.
    again = eu.also_upload(conn, [("emu", 101)], ["nobs"])
    assert len(_jobs(conn)) == 2
    assert again["encolados"] == 0 and again["resultados"][0]["job_id"] == source["id"]
    assert again["resultados"][0]["motivo"] == (f"Ya está en Subidas (#{source['id']}): llévala a otros trackers "
                                                "desde allí, con «Subir también a…».")
    # And the report counts it as made with eMuwarr now: «Subir también a…» offers it.
    assert eu.report(conn)["sources"][0]["made_with_app"] == 1


def test_what_does_not_go_records_nothing(conn, monkeypatch, tmp_path, enqueue):
    path = _file(tmp_path)
    _read(conn, "emu", (101, "Peli", 3 * GiB), (102, "Otra", 2 * GiB))
    _qbit(monkeypatch, _torrent(path, 3 * GiB))  # 101 has no library item; 102 no torrent

    out = eu.also_upload(conn, [("emu", 101), ("emu", 102), ("emu", 999)], ["nobs"])

    assert _jobs(conn) == []
    reasons = {r["torrent_id"]: r["motivo"] for r in out["resultados"]}
    assert reasons[101] == "Ningún elemento de la biblioteca tiene este fichero."
    assert reasons[102].startswith("qBittorrent no tiene ningún torrent")
    assert reasons[999] == ("Ya no está entre tus subidas leídas de eMuwarez, o qBittorrent no responde.")
    assert out["encolados"] == 0 and out["saltados"] == 3


def test_a_tracker_the_row_does_not_offer_is_skipped_with_its_reason(conn, monkeypatch, tmp_path, enqueue):
    path = _file(tmp_path)
    _movie(conn, path, 3 * GiB)
    _read(conn, "emu", (101, "Peli (2020) 1080p WEB-DL", 3 * GiB))
    _read(conn, "nobs", (5, "Peli 2020 1080p WEB-DL", 3 * GiB))  # already yours there
    _qbit(monkeypatch, _torrent(path, 3 * GiB))

    out = eu.also_upload(conn, [("emu", 101)], ["nobs"])

    assert _jobs(conn) == []  # it goes nowhere: not even recorded
    assert out["resultados"][0]["motivo"] == "Ya lo tienes subido a N.O.B.S."


def test_content_outside_the_allowed_roots_does_not_go(conn, monkeypatch, tmp_path, enqueue):
    import json
    _ready(conn, monkeypatch, tmp_path)
    set_setting(conn, "uploadrr.allowed_roots", json.dumps(["/data"]))
    conn.commit()
    out = eu.also_upload(conn, [("emu", 101)], ["nobs"])
    assert _jobs(conn) == [] and "allowed_roots" in out["resultados"][0]["motivo"]


def test_a_tracker_without_its_key_or_only_the_own_one_rejects_everything(conn, monkeypatch, tmp_path, enqueue):
    from emuwarez_uploadrr.services.also_upload import AlsoUploadRejected
    _ready(conn, monkeypatch, tmp_path)
    with pytest.raises(AlsoUploadRejected):
        eu.also_upload(conn, [("emu", 101)], ["mnv"])
    with pytest.raises(AlsoUploadRejected):
        eu.also_upload(conn, [("emu", 101)], ["emu"])
    with pytest.raises(AlsoUploadRejected):
        eu.also_upload(conn, [("emu", i) for i in range(1, 52)], ["nobs"])
    assert _jobs(conn) == []


@pytest.mark.parametrize("gone", ["paused", "without its key"])
def test_uploads_of_a_tracker_not_read_now_stay_and_go_to_another(conn, monkeypatch, tmp_path, enqueue, gone):
    """The tracker is paused, or closed and its key removed: its uploads are still seeded, so they can go elsewhere,
    from the torrent qBittorrent has."""
    from emuwarez_uploadrr.services.settings import set_paused
    from emuwarez_uploadrr.services.upload_execution.consultas import base_desde_para
    from tests.test_also_upload import _uploadrr_con_varias_fuentes
    uploadrr = _uploadrr_con_varias_fuentes(conn, tmp_path)
    _ready(conn, monkeypatch, tmp_path)
    before = eu.report(conn)
    assert before["not_read_now"] == [] and eu.other_trackers(conn)
    if gone == "paused":
        set_paused(conn, obtener("emu"), True)
    else:
        set_setting(conn, "emu.api_key", "")
    conn.commit()
    report = eu.report(conn)
    assert [r["torrent_id"] for r in report["rows"]] == [r["torrent_id"] for r in before["rows"]] == [101]
    assert report["not_read_now"] == ["eMuwarez"] and eu.other_trackers(conn)
    set_setting(conn, "emu.username", "otro")
    other_account = eu.report(conn)
    assert other_account["rows"] == [] and other_account["not_read_now"] == []
    set_setting(conn, "emu.username", "GRUPO")

    eu.also_upload(conn, [("emu", 101)], ["nobs"])
    source, copy = _jobs(conn)
    assert copy["tracker"] == "nobs"
    copy.update(prepared_path=source["prepared_path"], reanuda_uploadrr=1)
    sources = base_desde_para(copy, conn, str(uploadrr))
    assert sources == [f"QBIT:{1:040x}"]   # the tracker itself is not asked


def test_the_buttons_need_uploads_on_another_tracker_than_the_target(client, auth_headers):
    def available():
        return client.get("/api/uploads/otros-trackers", headers=auth_headers).json()["available"]

    with connect(db_path()) as c:
        assert not available()   # no key at all
        set_setting(c, "emu.api_key", "clave")
        set_setting(c, "emu.username", "GRUPO")
        _read(c, "emu", (1, "Peli", GiB))
        assert not available()   # only eMuwarez, as always
        set_setting(c, "lt.api_key", "clave")
        c.commit()
        assert not available()   # a key alone is no upload (Lat-Team can't be uploaded to yet)
        set_setting(c, "lt.api_key", "")
        set_setting(c, "nobs.username", "GRUPO")
        _read(c, "nobs")
        assert not available()   # N.O.B.S was read once, with nothing of yours
        _read(c, "nobs", (2, "Otra", GiB))
        assert available()       # N.O.B.S has no key now, but what you had there can go to eMuwarez
        c.execute("DELETE FROM emu_mis_torrents WHERE tracker = 'nobs'")
        c.execute("INSERT INTO upload_jobs (title, path, status, tracker, result_torrent_id) "
                  "VALUES ('Peli', 'x', 'completed', 'nobs', '5')")
        c.commit()
        assert available()       # or was uploaded there with eMuwarr
    assert client.get("/api/uploads/otros-trackers").status_code == 401


def test_several_go_as_one_batch_and_a_later_request_stays_in_it(conn, monkeypatch, tmp_path, enqueue):
    a, b, c = (_file(tmp_path, f"{n}.mkv") for n in ("A", "B", "C"))
    for path, size in ((a, GiB), (b, 2 * GiB), (c, 3 * GiB)):
        _movie(conn, path, size)
    _read(conn, "emu", (1, "A", GiB), (2, "B", 2 * GiB), (3, "C", 3 * GiB))
    _qbit(monkeypatch, _torrent(a, GiB), _torrent(b, 2 * GiB), _torrent(c, 3 * GiB))

    first = eu.also_upload(conn, [("emu", 1), ("emu", 2)], ["nobs"])
    second = eu.also_upload(conn, [("emu", 3)], ["nobs"], first["lote_id"])

    assert first["lote_id"] and first["encolados"] == 2 and second["lote_id"] == first["lote_id"]
    copies = [j for j in _jobs(conn) if j["copia_de_job_id"]]
    assert len(copies) == 3 and {j["lote_id"] for j in copies} == {first["lote_id"]}


def test_the_copy_of_an_adopted_upload_takes_its_name_except_on_emuwarez(conn, monkeypatch, tmp_path, enqueue):
    from emuwarez_uploadrr.services import upload_queue
    set_setting(conn, "nobs.api_key", "clave")
    _ready(conn, monkeypatch, tmp_path)
    eu.also_upload(conn, [("emu", 101)], ["nobs"])
    source, copy = _jobs(conn)
    assert upload_queue._titulo_de_la_copia(copy["id"], conn) == "Peli (2020) 1080p WEB-DL"

    # From N.O.B.S to eMuwarez: eMuwarez's own nomenclature (None leaves the proposal's title).
    conn.execute("UPDATE upload_jobs SET tracker = 'nobs' WHERE id = ?", (source["id"],))
    conn.execute("UPDATE upload_jobs SET tracker = 'emu' WHERE id = ?", (copy["id"],))
    conn.commit()
    assert upload_queue._titulo_de_la_copia(copy["id"], conn) is None
    # A copy of that copy to eMuwarez too: it seeds the same upload made outside, under the N.O.B.S name.
    conn.execute("UPDATE upload_jobs SET tracker = 'mnv', status = 'completed', prepared_path = ? WHERE id = ?",
                 (source["prepared_path"], copy["id"]))
    second = conn.execute(
        "INSERT INTO upload_jobs (library_item_id, title, path, status, tracker, copia_de_job_id) "
        "VALUES (?, 'copia', ?, 'queued', 'emu', ?)", (source["library_item_id"], source["prepared_path"],
                                                        copy["id"])).lastrowid
    conn.commit()
    assert upload_queue._titulo_de_la_copia(second, conn) is None
    # An upload made with eMuwarr of that same file, not a copy of the one made outside, keeps its title there.
    own = conn.execute(
        "INSERT INTO upload_jobs (library_item_id, title, path, prepared_path, status, tracker, result_torrent_id, "
        "uploadrr_command_json) VALUES (?, 'propia', ?, ?, 'completed', 'mnv', '5', ?)",
        (source["library_item_id"], source["prepared_path"], source["prepared_path"],
         json.dumps({"title": "Peli 2020 propia"}))).lastrowid
    third = conn.execute(
        "INSERT INTO upload_jobs (library_item_id, title, path, status, tracker, copia_de_job_id) "
        "VALUES (?, 'copia', ?, 'queued', 'emu', ?)", (source["library_item_id"], source["prepared_path"],
                                                        own)).lastrowid
    conn.commit()
    assert upload_queue._titulo_de_la_copia(third, conn) == "Peli 2020 propia"
    assert eu.adopted_of(conn, dict(conn.execute("SELECT * FROM upload_jobs WHERE id = ?", (own,)).fetchone())) is None
    # An upload made with eMuwarr keeps its title on eMuwarez too.
    conn.execute("UPDATE upload_jobs SET adoptada_qbit_hash = NULL WHERE id = ?", (source["id"],))
    conn.execute("UPDATE upload_jobs SET tracker = 'emu' WHERE id = ?", (copy["id"],))
    conn.commit()
    assert upload_queue._titulo_de_la_copia(copy["id"], conn) == "Peli (2020) 1080p WEB-DL"


def test_the_base_of_the_copy_comes_from_the_torrent_qbittorrent_seeds(conn, monkeypatch, tmp_path, enqueue):
    """The new torrent must have the same pieces: Uploadrr builds it from the adopted torrent (`QBIT:<hash>`) first."""
    from emuwarez_uploadrr.services.upload_execution.consultas import base_desde_para
    from tests.test_also_upload import _uploadrr_con_varias_fuentes
    uploadrr = _uploadrr_con_varias_fuentes(conn, tmp_path)
    _ready(conn, monkeypatch, tmp_path)
    eu.also_upload(conn, [("emu", 101)], ["nobs"])
    _source, copy = _jobs(conn)
    copy.update(prepared_path=_source["prepared_path"], reanuda_uploadrr=1)
    assert base_desde_para(copy, conn, str(uploadrr)) == [f"QBIT:{1:040x}", "EMU:101"]
    # Neither another torrent qBittorrent has of that file nor a BASE.torrent left in `tmp/<name>` by another file of
    # the same name: only that torrent, or the tracker's of that upload.
    path = _source["prepared_path"]
    _qbit(monkeypatch, _torrent(path, 3 * GiB), {**_torrent(path, 3 * GiB, tracker="http://otro/announce"), "hash": "a" * 40})
    tmp = uploadrr / "tmp" / os.path.basename(path)
    tmp.mkdir(parents=True)
    (tmp / "BASE.torrent").write_bytes(b"d4:infod4:name1:xee")
    (tmp / "meta.json").write_text('{"pasos_hechos": ["torrent"]}', encoding="utf-8")
    assert base_desde_para(copy, conn, str(uploadrr)) == [f"QBIT:{1:040x}", "EMU:101"]
    # An upload made with eMuwarr of that same file is not of that chain: the adopted copy doesn't take its torrent,
    # and a copy of it keeps its own BASE.torrent instead of the adopted torrent.
    own = conn.execute(
        "INSERT INTO upload_jobs (library_item_id, title, path, prepared_path, status, tracker, result_torrent_id) "
        "VALUES (?, 'propia', ?, ?, 'completed', 'mnv', '55')", (_source["library_item_id"], path, path)).lastrowid
    conn.commit()
    assert base_desde_para(copy, conn, str(uploadrr)) == [f"QBIT:{1:040x}", "EMU:101"]
    of_own = {**copy, "id": 999, "tracker": "ttr", "copia_de_job_id": own}
    assert base_desde_para(of_own, conn, str(uploadrr)) is None
    # Without that BASE.torrent it still may take the adopted upload's (the same file; Uploadrr checks the pieces), but
    # only after its own chain's.
    (tmp / "BASE.torrent").unlink()
    assert base_desde_para(of_own, conn, str(uploadrr))[-2:] == ["MNV:55", "EMU:101"]


def test_endpoint_enqueues_the_chosen_ones(client, auth_headers, monkeypatch, tmp_path):
    import json

    from emuwarez_uploadrr.services import mkv_remux, upload_queue
    c = connect(db_path())
    for prefix in ("emu", "nobs"):
        set_setting(c, f"{prefix}.api_key", "clave")
        set_setting(c, f"{prefix}.username", "GRUPO")
    set_setting(c, "qbit.url", "http://qbit.local:8080")
    set_setting(c, "uploadrr.allowed_roots", json.dumps([str(tmp_path)]))
    c.commit()
    monkeypatch.setattr(upload_queue, "_lanzar_trabajo", lambda job_id: None)
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda path: {"ok": True, "data": {"tracks": [
        {"id": 0, "type": "audio", "properties": {"language": "spa"}}]}})
    _ready(c, monkeypatch, tmp_path)
    c.close()

    row, = client.get("/api/uploads/externas", headers=auth_headers).json()["rows"]
    assert row["destinations"][0]["doubts"] == ["no_catalog"]
    pick = {"source": "emu", "torrent_id": 101, "trackers": {"nobs": ["no_catalog"]}, "match": row["match"]}
    body = {"uploads": [pick]}
    r = client.post("/api/uploads/externas/subir-tambien", json=body, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["encolados"] == 1 and r.json()["resultados"][0]["source"] == "emu"
    assert client.post("/api/uploads/externas/subir-tambien", json=body).status_code == 401
    r = client.post("/api/uploads/externas/subir-tambien", json={"uploads": [{**pick, "trackers": {"mnv": []}}]},
                    headers=auth_headers)
    assert r.status_code == 422
    # The same upload twice is refused, not cut down to its last trackers.
    twice = {"uploads": [pick, {**pick, "trackers": {"mnv": []}}]}
    r = client.post("/api/uploads/externas/subir-tambien", json=twice, headers=auth_headers)
    assert r.status_code == 422 and "Hay una subida repetida" in r.text


def test_only_what_was_on_screen_goes(conn, monkeypatch, tmp_path, enqueue):
    """An upload is sent with what the view showed: matched to something else since, or with a doubt it didn't show,
    even when it showed another one, it is skipped and records nothing. With fewer doubts than shown it goes."""
    item, path = _ready(conn, monkeypatch, tmp_path)
    conn.execute("DELETE FROM app_state WHERE key = ?",
                 (emu_catalog._clave(emu_catalog.SYNC_COMPLETED_STATE_KEY, obtener("nobs")),))  # a doubt on screen
    library = path.with_name("Biblioteca.mkv")
    os.link(path, library)  # the very file, at its own path
    conn.execute("UPDATE library_items SET path = ? WHERE id = ?", (str(library), item))
    conn.commit()
    key, row = ("emu", 101), _only(eu.report(conn))
    assert row["linked"] and row["destinations"][0]["doubts"] == ["no_catalog"]

    def send(doubts, match=row["match"]):
        pick = eu.Pick({"nobs": doubts}, match)
        return eu.also_upload(conn, [key], ["nobs"], picks={key: pick})["resultados"][0]
    said = "Ha cambiado desde que la marcaste: mírala otra vez en la lista y vuelve a marcarla."
    assert send(["no_catalog"], match="otra")["motivo"] == said and send([])["motivo"] == said

    library.unlink()
    library.write_bytes(b"y")  # another file of that size: the match is only a guess now
    assert _only(eu.report(conn))["match"] == row["match"]
    assert send(["no_catalog"])["motivo"] == said and _jobs(conn) == []

    library.unlink()
    os.link(path, library)
    assert send(["no_catalog", "guessed"])["status"] == "queued"


def test_each_upload_goes_to_its_own_trackers_and_one_unusable_does_not_stop_the_rest(
        conn, monkeypatch, tmp_path, enqueue):
    set_setting(conn, "mnv.api_key", "clave")
    set_setting(conn, "mnv.username", "GRUPO")
    _catalog_read(conn, "mnv")
    files = [_file(tmp_path, f"Peli{n}.2020.1080p.WEB-DL.mkv") for n in (1, 2)]
    for n, path in enumerate(files, 1):
        _movie(conn, path, n * GiB, tmdb=str(n))
    _read(conn, "emu", *((n, f"Peli{n} 2020 1080p WEB-DL", n * GiB) for n in (1, 2)))
    _qbit(monkeypatch, *(_torrent(path, n * GiB) for n, path in enumerate(files, 1)))
    rows = {r["torrent_id"]: r for r in eu.report(conn)["rows"]}

    def send(**trackers):
        picks = {("emu", int(k[1:])): eu.Pick({t: [] for t in ids}, rows[int(k[1:])]["match"])
                 for k, ids in trackers.items()}
        out = eu.also_upload(conn, list(picks), [t for p in picks.values() for t in p.trackers], picks=picks)
        return out, {(r["torrent_id"], r["tracker"], r["status"]) for r in out["resultados"]}
    out, results = send(t1=["nobs"], t2=["ttr", "mnv"])  # T.T.R. has no key
    assert results == {(1, "nobs", "queued"), (2, "mnv", "queued"), (2, "ttr", "blocked")}
    assert out["lote_id"] and {j["lote_id"] for j in _jobs(conn) if j["copia_de_job_id"]} == {out["lote_id"]}
    from emuwarez_uploadrr.services.also_upload import AlsoUploadRejected
    with pytest.raises(AlsoUploadRejected):
        send(t2=["ttr"])


def test_migration_adds_the_adopted_hash_to_a_previous_database(isolated_db):
    """Schema 71: `upload_jobs.adoptada_qbit_hash`, NULL on every existing upload; running it twice is harmless."""
    from emuwarez_uploadrr.database import _migrate_upload_jobs_adoptada, db, olvidar_esquema
    with db() as c:
        c.execute("INSERT INTO upload_jobs (title, path, status) VALUES ('X', '', 'completed')")
        c.execute("ALTER TABLE upload_jobs DROP COLUMN adoptada_qbit_hash")
        c.execute("DROP INDEX IF EXISTS idx_upload_jobs_copia_de")
        set_state(c, "schema_version", "70")
    olvidar_esquema()

    def copy_index(c):
        return [r[2] for r in c.execute("PRAGMA index_info(idx_upload_jobs_copia_de)")]

    with db() as c:
        assert [r["adoptada_qbit_hash"] for r in c.execute("SELECT adoptada_qbit_hash FROM upload_jobs")] == [None]
        assert copy_index(c) == ["copia_de_job_id"]
        _migrate_upload_jobs_adoptada(c)
        assert copy_index(c) == ["copia_de_job_id"]
        assert int(c.execute("SELECT value FROM app_state WHERE key = 'schema_version'").fetchone()[0]) >= 71
    olvidar_esquema()


def test_one_every_copy_check_blocks_is_not_left_recorded(conn, monkeypatch, tmp_path, enqueue):
    """The copy's own checks (here an audio track without language in the seeding file) run after recording it: with
    nothing queued the record goes, and the report offers it again."""
    from emuwarez_uploadrr.services import mkv_remux
    _ready(conn, monkeypatch, tmp_path)
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda path: {"ok": True, "data": {"tracks": [
        {"id": 0, "type": "audio", "properties": {"language": "und"}}]}})

    out = eu.also_upload(conn, [("emu", 101)], ["nobs"])

    assert out["encolados"] == 0 and out["resultados"][0]["job_id"] is None
    assert "no tiene idioma" in out["resultados"][0]["motivo"]
    assert _jobs(conn) == [] and conn.execute("SELECT COUNT(*) FROM upload_job_logs").fetchone()[0] == 0
    assert _only(eu.report(conn))["state"] == eu.READY


def test_the_record_is_dated_when_it_went_up_not_today(conn, monkeypatch, tmp_path, enqueue):
    _ready(conn, monkeypatch, tmp_path)
    conn.execute("UPDATE emu_mis_torrents SET subido_at = '2025-03-01T10:00:00.000000Z' WHERE torrent_id = 101")
    conn.commit()
    eu.also_upload(conn, [("emu", 101)], ["nobs"])
    source = _jobs(conn)[0]
    assert source["finished_at"] == source["created_at"] == source["updated_at"] == "2025-03-01T10:00:00.000000Z"


def test_the_record_keeps_the_library_fingerprints_and_a_replaced_release_stops_its_copies(
        conn, monkeypatch, tmp_path, enqueue):
    """Like a preparation, adoption notes the library's files: once Radarr replaces them, the content qBittorrent
    seeds is no longer the library's release, and «Subir también a…» refuses it."""
    import json
    import os

    from emuwarez_uploadrr.services import also_upload as also
    from emuwarez_uploadrr.services.upload_queue import original_cambiado
    _item, path = _ready(conn, monkeypatch, tmp_path)
    eu.also_upload(conn, [("emu", 101)], ["nobs"])
    source = _jobs(conn)[0]
    st = os.stat(path)
    assert json.loads(source["huellas_preparacion_json"]) == {path.name: {
        "tamano": st.st_size, "mtime_ns": st.st_mtime_ns, "inodo": st.st_ino}}
    assert not original_cambiado(conn, source)

    path.unlink()
    path.write_bytes(b"another release")  # the library's file, replaced
    assert original_cambiado(conn, source)
    set_setting(conn, "mnv.api_key", "clave")
    conn.commit()
    out = also.also_upload(conn, [source["id"]], ["mnv"])
    assert out["encolados"] == 0 and "La biblioteca tiene otro archivo" in out["resultados"][0]["motivo"]


def test_a_season_record_keys_its_fingerprints_by_the_episode_names_in_the_pack(conn, tmp_path):
    import json

    from emuwarez_uploadrr.services.upload_queue import library_fingerprints, original_cambiado
    library, pack = tmp_path / "lib", tmp_path / "seed" / "Serie.S01.GRUPO"
    library.mkdir()
    pack.mkdir(parents=True)
    for n in (1, 2):
        (library / f"Serie - S01E0{n}.mkv").write_bytes(b"x")
        (pack / f"Serie.S01E0{n}.1080p.mkv").write_bytes(b"x")
    season = _season(conn, *(str(library / f"Serie - S01E0{n}.mkv") for n in (1, 2)))
    prints, differs = library_fingerprints(conn, season, str(pack), True)
    prints = json.loads(prints)
    assert differs == []
    assert sorted(prints) == ["Serie.S01E01.1080p.mkv", "Serie.S01E02.1080p.mkv"]
    record = {"library_item_id": season, "huellas_preparacion_json": json.dumps(prints)}
    assert not original_cambiado(conn, record)
    # An episode the library drops (while a copy waits for its slot, say) is a change too.
    conn.execute("UPDATE library_items SET path = NULL WHERE parent_id = ? AND episode_number = 2", (season,))
    conn.commit()
    assert original_cambiado(conn, record)
    conn.execute("UPDATE library_items SET path = ? WHERE parent_id = ? AND episode_number = 2",
                 (str(library / "Serie - S01E02.mkv"), season))
    conn.commit()
    (library / "Serie - S01E02.mkv").unlink()  # one can't be read: nothing is known
    assert library_fingerprints(conn, season, str(pack), True)[0] is None


def test_a_season_pack_with_extras_named_by_the_episode_keeps_the_videos(conn, tmp_path):
    """A .nfo or .srt with the episode's SxxEyy sorts after its .mkv: the episode is still the video."""
    import json

    from emuwarez_uploadrr.services.upload_queue import library_fingerprints, pack_names_missing
    library, pack = tmp_path / "lib", tmp_path / "seed" / "Serie.S01.GRUPO"
    library.mkdir()
    pack.mkdir(parents=True)
    for n in (1, 2):
        (library / f"Serie - S01E0{n}.mkv").write_bytes(b"x")
        (pack / f"Serie.S01E0{n}.1080p.mkv").write_bytes(b"x")
        (pack / f"Serie.S01E0{n}.1080p.nfo").write_bytes(b"info de mas tamano")
        (pack / f"Serie.S01E0{n}.1080p.srt").write_bytes(b"12")
    season = _season(conn, *(str(library / f"Serie - S01E0{n}.mkv") for n in (1, 2)))
    assert pack_names_missing(conn, season, str(pack)) == []
    prints, differs = library_fingerprints(conn, season, str(pack), True)
    assert differs == []
    assert sorted(json.loads(prints)) == ["Serie.S01E01.1080p.mkv", "Serie.S01E02.1080p.mkv"]
    # An episode in a container that isn't a common video one is still found by its SxxEyy, beside its extras.
    (pack / "Serie.S01E02.1080p.mkv").unlink()
    (pack / "Serie.S01E02.1080p.mpg").write_bytes(b"x")
    (library / "Serie - S01E02.mkv").rename(library / "Serie - S01E02.mpg")
    conn.execute("UPDATE library_items SET path = ? WHERE parent_id = ? AND episode_number = 2",
                 (str(library / "Serie - S01E02.mpg"), season))
    conn.commit()
    assert pack_names_missing(conn, season, str(pack)) == []
    assert sorted(json.loads(library_fingerprints(conn, season, str(pack), True)[0])) == [
        "Serie.S01E01.1080p.mkv", "Serie.S01E02.1080p.mpg"]
    # The episode's very name is there: it wins over another video of that SxxEyy.
    (library / "Serie - S01E02.mpg").rename(library / "Serie.S01E02.1080p.mpg")
    conn.execute("UPDATE library_items SET path = ? WHERE parent_id = ? AND episode_number = 2",
                 (str(library / "Serie.S01E02.1080p.mpg"), season))
    conn.commit()
    (pack / "Serie.S01E02.720p.mkv").write_bytes(b"otro")
    prints, differs = library_fingerprints(conn, season, str(pack), True)
    assert differs == [] and "Serie.S01E02.1080p.mpg" in json.loads(prints)


def test_a_movie_seeded_as_a_folder_goes_nowhere_yet(conn, monkeypatch, tmp_path, enqueue):
    """A copy of a movie prepares one file (or a full disc): a folder with the video and its .nfo is said, not sent."""
    folder = tmp_path / "seed" / "Peli.2020.1080p.WEB-DL-GRUPO"
    folder.mkdir(parents=True)
    (folder / "Peli.2020.1080p.WEB-DL-GRUPO.mkv").write_bytes(b"x")
    item = _movie(conn, folder / "Peli.2020.1080p.WEB-DL-GRUPO.mkv", 3 * GiB)
    _read(conn, "emu", (101, "Peli (2020) 1080p WEB-DL", 3 * GiB + 2048))
    _qbit(monkeypatch, _torrent(folder, 3 * GiB + 2048))

    row = _only(eu.report(conn))
    assert (row["state"], row["item_id"], row["destinations"]) == (eu.NOWHERE, item, [])
    assert row["reason"] == ("Es una película en una carpeta: de momento solo se llevan a otros trackers las de un "
                             "fichero, los discos completos y las temporadas.")
    out = eu.also_upload(conn, [("emu", 101)], ["nobs"])
    assert _jobs(conn) == [] and out["resultados"][0]["motivo"] == row["reason"]


def test_an_unknown_source_tracker_is_rejected(client, auth_headers):
    body = {"uploads": [{"source": "nadie", "torrent_id": 1, "trackers": {"nobs": []}, "match": "x"}]}
    r = client.post("/api/uploads/externas/subir-tambien", json=body, headers=auth_headers)
    assert r.status_code == 422 and r.json() == {"detail": "Tracker desconocido: 'nadie'."}


def test_a_record_another_requests_copy_uses_is_not_deleted(conn, monkeypatch, tmp_path, enqueue):
    """Two requests at once: this one's copies were all blocked, but the other queued one from the same record."""
    item, path = _ready(conn, monkeypatch, tmp_path)
    row = _only(eu.report(conn))
    job_id, status, _why = eu._adopt_row(conn, row)
    assert status == eu.CREATED
    conn.execute("INSERT INTO upload_jobs (library_item_id, title, path, status, tracker, copia_de_job_id) "
                 "VALUES (?, 'copia', ?, 'queued', 'nobs', ?)", (item, str(path), job_id))
    conn.commit()
    eu._settle_adopted(conn, job_id, row, queued=False)
    assert [j["id"] for j in _jobs(conn)][0] == job_id


def test_a_record_left_without_copies_is_offered_again_and_reused(conn, monkeypatch, tmp_path, enqueue):
    """The app stopped between recording an upload made outside and queueing its copies: the report lists it again,
    and sending it queues the copy from that same record."""
    _ready(conn, monkeypatch, tmp_path)
    job_id, _status, _why = eu._adopt_row(conn, _only(eu.report(conn)))

    row = _only(eu.report(conn))
    assert row["state"] == eu.READY and eu.report(conn)["sources"][0]["made_with_app"] == 0
    out = eu.also_upload(conn, [("emu", 101)], ["nobs"])

    source, copy = _jobs(conn)
    assert source["id"] == job_id and copy["copia_de_job_id"] == job_id and out["encolados"] == 1
    assert eu.report(conn)["sources"][0]["made_with_app"] == 1


def test_a_file_matched_only_by_size_is_to_review_unless_it_is_the_librarys_own(conn, monkeypatch, tmp_path):
    """qBittorrent seeds another path of the same size: a hardlink of the library's file is it; a copy may not be."""
    library = tmp_path / "lib" / "Peli (2020).mkv"
    library.parent.mkdir()
    library.write_bytes(b"x")
    _movie(conn, library, 3 * GiB)
    seeded = tmp_path / "seed" / "Peli.2020.1080p.WEB-DL-GRUPO.mkv"
    seeded.parent.mkdir()
    os.link(library, seeded)
    _read(conn, "emu", (1, "Peli (2020) 1080p WEB-DL", 3 * GiB))
    _qbit(monkeypatch, _torrent(seeded, 3 * GiB))
    assert _only(eu.report(conn))["destinations"][0]["state"] == eu.POSSIBLE

    seeded.unlink()
    seeded.write_bytes(b"x")  # a copy: same size, another file
    destination = _only(eu.report(conn))["destinations"][0]
    assert destination == {"tracker": "nobs", "state": eu.REVIEW, "search_url": None, "doubts": ["guessed"], "text": (
        "Reconocida solo por el tamaño: comprueba que es el mismo release que el de la biblioteca.")}


def test_a_pack_whose_episodes_are_not_named_by_sxxeyy_is_not_sent(conn, monkeypatch, tmp_path, enqueue):
    """A copy finds each episode in the pack by its SxxEyy: one it wouldn't find is said before recording anything."""
    library, pack = tmp_path / "lib", tmp_path / "seed" / "Serie.S01.Temporada"
    library.mkdir()
    pack.mkdir(parents=True)
    for n in (1, 2):
        (library / f"Serie - S01E0{n}.mkv").write_bytes(b"x")
        (pack / f"Capitulo {n}.mkv").write_bytes(b"x")
    _season(conn, *(str(library / f"Serie - S01E0{n}.mkv") for n in (1, 2)))
    _read(conn, "emu", (7, "Serie S01", 2 * GiB + 100))
    _qbit(monkeypatch, _torrent(pack, 2 * GiB + 100))
    assert _only(eu.report(conn))["state"] == eu.READY

    out = eu.also_upload(conn, [("emu", 7)], ["nobs"])

    assert _jobs(conn) == []
    assert out["resultados"][0]["motivo"] == (
        "En la carpeta no se reconoce por su SxxEyy: Serie - S01E01.mkv, Serie - S01E02.mkv.")


def test_a_pack_whose_episodes_carry_no_sxxeyy_on_either_side_is_not_sent(conn, monkeypatch, tmp_path, enqueue):
    """Library and pack both name the episodes without SxxEyy: a file of the same name is not enough to tell them."""
    library, pack = tmp_path / "lib", tmp_path / "seed" / "Serie.S01.Temporada"
    library.mkdir()
    pack.mkdir(parents=True)
    for n in (1, 2):
        (library / f"Capitulo {n}.mkv").write_bytes(b"x")
        (pack / f"Capitulo {n}.mkv").write_bytes(b"x")
    _season(conn, *(str(library / f"Capitulo {n}.mkv") for n in (1, 2)))
    _read(conn, "emu", (7, "Serie S01", 2 * GiB + 100))
    _qbit(monkeypatch, _torrent(pack, 2 * GiB + 100))

    out = eu.also_upload(conn, [("emu", 7)], ["nobs"])

    assert _jobs(conn) == []
    assert out["resultados"][0]["motivo"] == "En la carpeta no se reconoce por su SxxEyy: Capitulo 1.mkv, Capitulo 2.mkv."


def test_a_send_that_fails_halfway_leaves_no_record_without_copies(conn, monkeypatch, tmp_path, enqueue):
    """The first upload is recorded, the second's recording raises: the first one's record goes with the error."""
    a, b = (_file(tmp_path, f"{n}.mkv") for n in ("A", "B"))
    _movie(conn, a, GiB)
    _movie(conn, b, 2 * GiB)
    _read(conn, "emu", (1, "A", GiB), (2, "B", 2 * GiB))
    _qbit(monkeypatch, _torrent(a, GiB), _torrent(b, 2 * GiB))
    adopt = eu._adopt_row

    def second_fails(c, row, **kw):
        if row["torrent_id"] == 2:
            raise RuntimeError("disco lleno")
        return adopt(c, row, **kw)
    monkeypatch.setattr(eu, "_adopt_row", second_fails)

    with pytest.raises(RuntimeError):
        eu.also_upload(conn, [("emu", 1), ("emu", 2)], ["nobs"])
    assert _jobs(conn) == []


def test_an_error_while_queuing_keeps_the_copies_already_queued_and_says_why_for_the_rest(
        conn, monkeypatch, tmp_path, enqueue):
    """«Subir también a…» fails on the second copy: the first, already written, is returned as queued with its record;
    the second is reported with the error and its record, which nothing copies, goes."""
    from emuwarez_uploadrr.services import upload_queue
    a, b = (_file(tmp_path, f"{n}.mkv") for n in ("A", "B"))
    _movie(conn, a, GiB)
    _movie(conn, b, 2 * GiB)
    _read(conn, "emu", (1, "A", GiB), (2, "B", 2 * GiB))
    _qbit(monkeypatch, _torrent(a, GiB), _torrent(b, 2 * GiB))
    queue = upload_queue.queue_copia_a_otro_tracker
    calls = []

    def second_fails(c, source, tracker, **kw):
        calls.append(source["id"])
        if len(calls) == 2:
            raise RuntimeError("disco lleno")
        return queue(c, source, tracker, **kw)
    monkeypatch.setattr(upload_queue, "queue_copia_a_otro_tracker", second_fails)

    out = eu.also_upload(conn, [("emu", 1), ("emu", 2)], ["nobs"])

    source, copy = _jobs(conn)
    assert (source["result_torrent_id"], copy["copia_de_job_id"], copy["tracker"]) == ("1", source["id"], "nobs")
    by_torrent = {r["torrent_id"]: r for r in out["resultados"]}
    assert by_torrent[1]["status"] == "queued" and by_torrent[1]["nuevo_job_id"] == copy["id"]
    assert by_torrent[2]["status"] == "blocked" and by_torrent[2]["job_id"] is None
    assert by_torrent[2]["motivo"] == "No se pudo encolar por un error inesperado: disco lleno"
    assert out["encolados"] == 1 and out["saltados"] == 1


def test_an_error_after_a_copy_was_written_still_reports_it_as_queued(conn, monkeypatch, tmp_path, enqueue):
    """The second copy is written and committed, then something raises before its result comes back: it is reported as
    queued with its id, and its record stays."""
    from emuwarez_uploadrr.services import upload_queue
    a, b = (_file(tmp_path, f"{n}.mkv") for n in ("A", "B"))
    _movie(conn, a, GiB)
    _movie(conn, b, 2 * GiB)
    _read(conn, "emu", (1, "A", GiB), (2, "B", 2 * GiB))
    _qbit(monkeypatch, _torrent(a, GiB), _torrent(b, 2 * GiB))
    queue = upload_queue.queue_copia_a_otro_tracker
    calls = []

    def fails_after_writing(c, source, tracker, **kw):
        calls.append(source["id"])
        r = queue(c, source, tracker, **kw)
        if len(calls) == 2:
            raise RuntimeError("se cortó")
        return r
    monkeypatch.setattr(upload_queue, "queue_copia_a_otro_tracker", fails_after_writing)

    out = eu.also_upload(conn, [("emu", 1), ("emu", 2)], ["nobs"])

    jobs = _jobs(conn)
    copies = {j["copia_de_job_id"]: j["id"] for j in jobs if j["copia_de_job_id"]}
    assert len(jobs) == 4 and len(copies) == 2
    by_torrent = {r["torrent_id"]: r for r in out["resultados"]}
    assert all(r["status"] == "queued" and r["nuevo_job_id"] == copies[r["job_id"]] for r in by_torrent.values())
    assert out["encolados"] == 2


def test_a_record_adopted_again_by_another_request_before_the_copy_is_not_copied_nor_settled_by_this_one(
        conn, monkeypatch, tmp_path, enqueue):
    """Between this request's adoption and its copy, another one brings the record up to another torrent: this one
    copies nothing from a version it didn't choose, and leaves that record to the request that adopted it."""
    _ready(conn, monkeypatch, tmp_path)
    adopt = eu._adopt_row

    def then_another_request(c, row, **kw):
        out = adopt(c, row, **kw)
        assert adopt(c, {**row, "hash": "d" * 40})[:2] == (out[0], eu.REUSED)
        return out
    monkeypatch.setattr(eu, "_adopt_row", then_another_request)

    out = eu.also_upload(conn, [("emu", 101)], ["nobs"])

    (record,) = _jobs(conn)
    assert record["adoptada_qbit_hash"] == "d" * 40  # still there, as the other request left it
    (res,) = out["resultados"]
    assert res["status"] == "blocked" and "cambió mientras se encolaba" in res["motivo"]
    assert conn.execute("SELECT COUNT(*) FROM upload_job_logs WHERE upload_job_id = ?", (record["id"],)).fetchone()[0] == 0


def test_a_copy_whose_thread_started_counts_as_queued_even_if_it_failed_before_its_result_was_read(
        conn, monkeypatch, tmp_path, enqueue):
    """Its thread started and failed at once; then reading its row back raised: it was queued all the same."""
    from emuwarez_uploadrr.services import upload_execution, upload_queue
    _ready(conn, monkeypatch, tmp_path)

    def starts_and_fails(job_id):
        conn.execute("UPDATE upload_jobs SET status = 'failed' WHERE id = ?", (job_id,))
        conn.commit()
    monkeypatch.setattr(upload_queue, "_lanzar_trabajo", starts_and_fails)
    real_get = upload_execution.get_upload_job

    def unreadable_copy(job_id, conn=None):
        job = real_get(job_id, conn=conn)
        if job and job.get("copia_de_job_id") and job["status"] == "failed":
            raise RuntimeError("lectura fallida")
        return job
    monkeypatch.setattr(upload_execution, "get_upload_job", unreadable_copy)

    out = eu.also_upload(conn, [("emu", 101)], ["nobs"])

    source, copy = _jobs(conn)
    (res,) = out["resultados"]
    assert res["status"] == "queued" and res["nuevo_job_id"] == copy["id"] and out["encolados"] == 1


def test_queued_copies_are_returned_even_if_closing_their_record_fails(conn, monkeypatch, tmp_path, enqueue):
    _ready(conn, monkeypatch, tmp_path)

    def busy(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(eu, "_settle_adopted", busy)

    out = eu.also_upload(conn, [("emu", 101)], ["nobs"])

    source, copy = _jobs(conn)
    assert out["encolados"] == 1 and out["resultados"][0]["nuevo_job_id"] == copy["id"]
    assert out["resultados"][0]["job_id"] == source["id"]


def test_a_record_with_no_copy_is_not_named_if_closing_it_fails(conn, monkeypatch, tmp_path, enqueue):
    """Another request that uses it can still delete it."""
    from emuwarez_uploadrr.services import mkv_remux
    _ready(conn, monkeypatch, tmp_path)
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda path: {"ok": True, "data": {"tracks": [
        {"id": 0, "type": "audio", "properties": {"language": "und"}}]}})

    def busy(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(eu, "_settle_adopted", busy)

    out = eu.also_upload(conn, [("emu", 101)], ["nobs"])

    assert out["encolados"] == 0 and out["resultados"][0]["job_id"] is None


def test_a_copy_whose_thread_never_started_keeps_its_id_but_is_not_counted_as_queued(
        conn, monkeypatch, tmp_path, enqueue):
    """The copy is written, then its thread can't start (_lanzar_trabajo fails it and raises): it is reported with its
    id and the reason, not as queued, and its record stays (a copy points at it)."""
    import threading

    from emuwarez_uploadrr.services import upload_queue
    _ready(conn, monkeypatch, tmp_path)
    monkeypatch.setattr(upload_queue, "_lanzar_trabajo", _REAL_LAUNCH)

    def no_threads(*a, **k):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr(threading.Thread, "start", no_threads)

    out = eu.also_upload(conn, [("emu", 101)], ["nobs"])

    source, copy = _jobs(conn)
    (res,) = out["resultados"]
    assert copy["status"] == "failed" and res["status"] == "blocked" and res["nuevo_job_id"] == copy["id"]
    assert res["job_id"] == source["id"] and "No se pudo encolar" in res["motivo"]
    assert out["encolados"] == 0


def test_a_record_already_deleted_by_another_request_is_settled_without_error(conn, monkeypatch, tmp_path, enqueue):
    _ready(conn, monkeypatch, tmp_path)
    job_id, _status, _why = eu._adopt_row(conn, _only(eu.report(conn)))
    conn.execute("DELETE FROM upload_jobs WHERE id = ?", (job_id,))
    conn.commit()
    eu._settle_adopted(conn, job_id, {"source": "emu", "torrent_id": 101, "path": "x"}, queued=True)
    eu._settle_adopted(conn, job_id, {"source": "emu", "torrent_id": 101, "path": "x"}, queued=False)
    assert conn.execute("SELECT COUNT(*) FROM upload_job_logs WHERE upload_job_id = ?", (job_id,)).fetchone()[0] == 0


def test_a_failing_provenance_line_does_not_hide_the_queued_copies(conn, monkeypatch, tmp_path, enqueue):
    from emuwarez_uploadrr.services import upload_execution
    _ready(conn, monkeypatch, tmp_path)

    def broken(*a, **k):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(upload_execution, "append_upload_log", broken)
    out = eu.also_upload(conn, [("emu", 101)], ["nobs"])
    assert out["encolados"] == 1 and out["resultados"][0]["nuevo_job_id"]


def test_a_reused_record_with_its_line_is_deleted_whole_when_nothing_goes(conn, monkeypatch, tmp_path, enqueue):
    """A record left with its provenance line (its only copy was deleted) and offered again: when every destination
    blocks this time, it goes with its line (they point at it), and the send still answers with the reasons."""
    from emuwarez_uploadrr.services import mkv_remux
    _ready(conn, monkeypatch, tmp_path)
    eu.also_upload(conn, [("emu", 101)], ["nobs"])
    source, copy = _jobs(conn)
    conn.execute("DELETE FROM upload_jobs WHERE id = ?", (copy["id"],))
    conn.commit()
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda path: {"ok": True, "data": {"tracks": [
        {"id": 0, "type": "audio", "properties": {"language": "und"}}]}})

    from emuwarez_uploadrr.services import events
    seen = []
    monkeypatch.setattr(events, "publish", lambda name, data: seen.append((name, data)))

    out = eu.also_upload(conn, [("emu", 101)], ["nobs"])

    assert out["encolados"] == 0 and out["resultados"][0]["motivo"]
    assert _jobs(conn) == []
    assert not conn.execute("SELECT 1 FROM upload_job_logs WHERE upload_job_id = ?", (source["id"],)).fetchone()
    # A page that read it while the destinations were checked drops it.
    assert (events.EVENT_UPLOAD_STATUS, {"job_id": source["id"]}) in seen


def test_an_adopted_record_with_copies_is_not_deleted_before_them(conn, monkeypatch, tmp_path, enqueue):
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job
    _ready(conn, monkeypatch, tmp_path)
    eu.also_upload(conn, [("emu", 101)], ["nobs"])
    source, copy = _jobs(conn)
    conn.execute("UPDATE upload_jobs SET status = 'failed' WHERE id = ?", (copy["id"],))
    conn.commit()
    r = delete_upload_job(source["id"], confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)
    assert not r["ok"] and f"#{copy['id']}" in r["message"]
    assert delete_upload_job(copy["id"], confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]
    assert delete_upload_job(source["id"], confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]


def test_a_copy_of_an_adopted_record_with_its_own_copies_is_not_deleted_before_them(
        conn, monkeypatch, tmp_path, enqueue):
    """Deleting the copy between the record and a copy of it would cut that one off from the record it checks against."""
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job
    _ready(conn, monkeypatch, tmp_path)
    eu.also_upload(conn, [("emu", 101)], ["nobs"])
    source, copy = _jobs(conn)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(upload_jobs)") if r[1] not in ("id", "copia_de_job_id",
                                                                                         "tracker", "status")]
    conn.execute(f"INSERT INTO upload_jobs ({', '.join(cols)}, copia_de_job_id, tracker, status) "
                 f"SELECT {', '.join(cols)}, id, 'mnv', 'failed' FROM upload_jobs WHERE id = ?", (copy["id"],))
    conn.execute("UPDATE upload_jobs SET status = 'failed' WHERE id = ?", (copy["id"],))
    conn.commit()
    grandchild = conn.execute("SELECT MAX(id) FROM upload_jobs").fetchone()[0]
    r = delete_upload_job(copy["id"], confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)
    assert not r["ok"] and f"#{grandchild}" in r["message"]
    assert delete_upload_job(grandchild, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]
    assert delete_upload_job(copy["id"], confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]
    assert delete_upload_job(source["id"], confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]


def test_a_copy_queued_while_its_adopted_record_is_being_deleted_keeps_it(conn, monkeypatch, tmp_path, enqueue):
    """The copy check runs again under the write lock where the rows go: a copy queued after the first check wins."""
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, ciclo_de_vida, delete_upload_job
    _ready(conn, monkeypatch, tmp_path)
    job_id, _status, _why = eu._adopt_row(conn, _only(eu.report(conn)))
    real, calls = ciclo_de_vida._copy_of_adopted, []

    def racing(c, chain):
        calls.append(chain)
        if len(calls) == 1:  # another request queues a copy right after the first check
            eu.also_upload(conn, [("emu", 101)], ["nobs"])
            return None
        # The second check holds the write lock until the rows are gone: no other request can queue a copy meanwhile.
        other = sqlite3.connect(c.execute("PRAGMA database_list").fetchone()[2], timeout=0)
        try:
            with pytest.raises(sqlite3.OperationalError):
                other.execute("BEGIN IMMEDIATE")
        finally:
            other.close()
        return real(c, chain)
    monkeypatch.setattr(ciclo_de_vida, "_copy_of_adopted", racing)
    r = delete_upload_job(job_id, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)
    assert not r["ok"] and len(calls) == 2
    assert conn.execute("SELECT 1 FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
    assert conn.execute("SELECT COUNT(*) FROM upload_jobs WHERE copia_de_job_id = ?", (job_id,)).fetchone()[0] == 1


def test_two_of_your_uploads_of_one_size_need_the_name_to_tell_their_torrent(conn, monkeypatch, tmp_path):
    """A size shared by two of your uploads on that tracker says nothing about which one a torrent is."""
    path = _file(tmp_path)
    _movie(conn, path, GiB)
    _qbit(monkeypatch, _torrent(path, GiB))
    _read(conn, "emu", (1, "Peli 2020 1080p", GiB), (2, "Otra 2019", GiB))
    rows = {r["torrent_id"]: r for r in eu.report(conn)["rows"]}
    assert rows[1]["state"] == rows[2]["state"] == eu.AMBIGUOUS

    _read(conn, "emu", (1, "Peli.2020.1080p.WEB-DL", GiB), (2, "Otra 2019", GiB))
    rows = {r["torrent_id"]: r for r in eu.report(conn)["rows"]}
    assert rows[1]["state"] == eu.READY and rows[1]["path"] == str(path)
    assert rows[2]["state"] == eu.AMBIGUOUS

    # Two names that read the same (and the same size): not even the name tells them apart.
    _read(conn, "emu", (1, "Peli.2020.1080p.WEB-DL", GiB), (2, "Peli 2020 1080p WEB-DL", GiB))
    rows = {r["torrent_id"]: r for r in eu.report(conn)["rows"]}
    assert rows[1]["state"] == rows[2]["state"] == eu.AMBIGUOUS


def test_a_library_file_replaced_after_the_match_records_nothing(conn, monkeypatch, tmp_path, enqueue):
    """Radarr replaced the library's file (by path, here another size) between the report and the send: fingerprints
    taken now would describe the new release beside the old content, so nothing is recorded."""
    seeded = _file(tmp_path)
    library = tmp_path / "lib" / "Peli (2020).mkv"
    library.parent.mkdir()
    os.link(seeded, library)  # the library's own file: a hardlink, so it can go
    item = _movie(conn, library, 1)
    _read(conn, "emu", (101, "Peli 2020", 1))
    _qbit(monkeypatch, _torrent(seeded, 1))
    row = _only(eu.report(conn))
    assert row["item_id"] == item and row["destinations"][0]["state"] == eu.POSSIBLE

    monkeypatch.setattr(eu, "report", lambda c, only=None: {"rows": [row]})  # the report read before the swap
    said = f"La biblioteca ya no tiene lo que siembra qBittorrent ({seeded.name}): vuelve a abrir el informe."
    for replacement in (b"another release", b"y"):  # another size, and the same size (no longer that very file)
        library.unlink()
        library.write_bytes(replacement)
        out = eu.also_upload(conn, [("emu", 101)], ["nobs"])
        assert _jobs(conn) == []
        assert out["resultados"][0]["motivo"] == said
    # Or the library lost the item's file altogether: nothing to fingerprint, nothing recorded either.
    conn.execute("UPDATE library_items SET path = NULL WHERE id = ?", (item,))
    conn.commit()
    out = eu.also_upload(conn, [("emu", 101)], ["nobs"])
    assert _jobs(conn) == [] and out["resultados"][0]["motivo"] == said


def test_a_record_left_without_copies_takes_the_new_match_and_one_with_a_copy_is_left_alone(
        conn, monkeypatch, tmp_path, enqueue):
    """The record of an earlier send that queued nothing is brought up to what the report matches now; once a copy
    uses it, it is in Subidas and a new match changes nothing."""
    item, path = _ready(conn, monkeypatch, tmp_path)
    job_id, status, _why = eu._adopt_row(conn, _only(eu.report(conn)))
    assert status == eu.CREATED
    # qBittorrent seeds it under another torrent now.
    _qbit(monkeypatch, {**_torrent(path, 3 * GiB), "hash": "e" * 40})
    row = _only(eu.report(conn))
    # The tracker gives its date now: the record takes it.
    conn.execute("UPDATE emu_mis_torrents SET subido_at = '2026-11-01T10:00:00+00:00' WHERE torrent_id = 101")
    conn.commit()
    assert eu._adopt_row(conn, row)[:2] == (job_id, eu.REUSED)
    assert _jobs(conn)[0]["adoptada_qbit_hash"] == "e" * 40
    assert _jobs(conn)[0]["finished_at"] == "2026-11-01T10:00:00+00:00"

    conn.execute("INSERT INTO upload_jobs (library_item_id, title, path, status, tracker, copia_de_job_id) "
                 "VALUES (?, 'copia', ?, 'queued', 'nobs', ?)", (item, str(path), job_id))
    conn.commit()
    _qbit(monkeypatch, {**_torrent(path, 3 * GiB), "hash": "d" * 40})
    assert eu._adopt_row(conn, {**row, "hash": "d" * 40})[:2] == (job_id, eu.IN_UPLOADS)
    assert _jobs(conn)[0]["adoptada_qbit_hash"] == "e" * 40


def test_a_record_left_without_copies_is_settled_once_by_the_send_that_reuses_it(conn, monkeypatch, tmp_path, enqueue):
    """A record an interrupted send left behind is reused by the next one: once its copy is queued it gets its line
    saying where it came from, only once however many sends settle it (again only if it now stands for other content)."""
    _item, path = _ready(conn, monkeypatch, tmp_path)
    job_id, status, _why = eu._adopt_row(conn, _only(eu.report(conn)))  # (its send stopped before settling it)
    assert status == eu.CREATED
    out = eu.also_upload(conn, [("emu", 101)], ["nobs"])
    assert out["encolados"] == 1 and out["resultados"][0]["job_id"] == job_id
    logs = lambda: conn.execute("SELECT COUNT(*) FROM upload_job_logs WHERE upload_job_id = ?", (job_id,)).fetchone()[0]
    assert logs() == 1
    eu._settle_adopted(conn, job_id, {"source": "emu", "torrent_id": 101, "path": str(path)}, queued=True)
    assert logs() == 1
    eu._settle_adopted(conn, job_id, {"source": "emu", "torrent_id": 101, "path": str(path) + ".otro"}, queued=True)
    assert logs() == 2


def test_without_a_date_from_the_tracker_the_record_has_none_and_is_not_uploaded_today(
        conn, monkeypatch, tmp_path, enqueue):
    from emuwarez_uploadrr.services.widget import contadores
    _ready(conn, monkeypatch, tmp_path)
    eu.also_upload(conn, [("emu", 101)], ["nobs"])
    source = _jobs(conn)[0]
    assert source["finished_at"] is None and source["created_at"]
    assert contadores(conn)["subidas_hoy"] == 0


def test_the_copy_of_an_adopted_upload_needs_that_very_torrent_whole(conn, monkeypatch, tmp_path, enqueue):
    """qBittorrent still seeds the file, but under another torrent (other pieces): the copy would not match it."""
    from emuwarez_uploadrr.services import also_upload as also
    _item, path = _ready(conn, monkeypatch, tmp_path)
    eu.also_upload(conn, [("emu", 101)], ["nobs"])
    source = _jobs(conn)[0]
    set_setting(conn, "mnv.api_key", "clave")
    conn.commit()
    _qbit(monkeypatch, {**_torrent(path, 3 * GiB), "hash": "c" * 40})
    out = also.also_upload(conn, [source["id"]], ["mnv"])
    assert out["encolados"] == 0
    assert out["resultados"][0]["motivo"] == (
        f"qBittorrent ya no siembra entero el torrent {source['adoptada_qbit_hash'][:8]}… de la subida hecha fuera de "
        f"eMuwarr con «{path.name}»: la copia necesita sus mismas piezas.")
    # A completed copy of it too: its launch takes its base from that torrent first (consultas.base_desde_para), so
    # its own torrent of the file being whole is not enough.
    copy = _jobs(conn)[1]
    conn.execute("UPDATE upload_jobs SET status = 'completed', result_torrent_id = '77', prepared_path = ? WHERE id = ?",
                 (str(path), copy["id"]))
    conn.commit()
    _qbit(monkeypatch, {**_torrent(path, 3 * GiB, tracker=f"{obtener('nobs').url}/announce/x"), "hash": "c" * 40})
    out = also.also_upload(conn, [source["id"], copy["id"]], ["mnv"])
    assert out["encolados"] == 0
    assert all(r["motivo"].startswith("qBittorrent ya no siembra entero el torrent") for r in out["resultados"]), out
    # With that torrent whole again, the copy goes.
    _qbit(monkeypatch, {**_torrent(path, 3 * GiB), "hash": source["adoptada_qbit_hash"]})
    out = also.also_upload(conn, [copy["id"]], ["mnv"])
    assert out["encolados"] == 1, out


def test_subir_tambien_from_an_adopted_upload_keeps_the_reports_duplicate_checks(conn, monkeypatch, tmp_path, enqueue):
    """From Subidas, an adopted upload (or a copy of it) isn't offered to a tracker qBittorrent already seeds that
    content for, or where one of your uploads has its size and name; one made with eMuwarr is not asked this."""
    from emuwarez_uploadrr.services import also_upload as also
    _item, path = _ready(conn, monkeypatch, tmp_path)
    eu.also_upload(conn, [("emu", 101)], ["nobs"])
    source, copy = _jobs(conn)
    set_setting(conn, "mnv.api_key", "clave")
    conn.commit()
    assert "mnv" in [t.id for t in also.offered(conn, source)[0]]

    _qbit(monkeypatch, _torrent(path, 3 * GiB),
          {**_torrent(path, 3 * GiB, tracker=f"{obtener('mnv').url}/announce/x"), "hash": "b" * 40})
    offered, notes = also.offered(conn, source)
    assert "mnv" not in [t.id for t in offered] and "Ya lo tienes subido a Milnueve." in notes
    out = also.also_upload(conn, [source["id"]], ["mnv"])
    assert out["resultados"][0]["motivo"] == "Ya lo tienes subido a Milnueve."
    # A completed copy of it seeds the same content: the same holds from it.
    conn.execute("UPDATE upload_jobs SET status = 'completed', prepared_path = ? WHERE id = ?", (str(path), copy["id"]))
    conn.commit()
    copied = dict(conn.execute("SELECT * FROM upload_jobs WHERE id = ?", (copy["id"],)).fetchone())
    assert eu.already_yours_on(conn, copied, "mnv") == "Ya lo tienes subido a Milnueve."

    _qbit(monkeypatch, _torrent(path, 3 * GiB))
    set_setting(conn, "mnv.username", "GRUPO")
    _read(conn, "mnv", (9, "Peli (2020) 1080p WEB-DL", 3 * GiB))
    assert eu.already_yours_on(conn, source, "mnv") == "Ya lo tienes subido a Milnueve."
    # A reading of another account (the user changed since) says nothing about yours.
    set_setting(conn, "mnv.username", "OTRO")
    conn.commit()
    assert eu.already_yours_on(conn, source, "mnv") is None
    set_setting(conn, "mnv.username", "GRUPO")
    conn.commit()
    _read(conn, "mnv", (9, "Otra cosa", 3 * GiB))
    assert eu.already_yours_on(conn, source, "mnv") is None
    conn.execute("UPDATE upload_jobs SET adoptada_qbit_hash = NULL")
    conn.commit()
    _read(conn, "mnv", (9, "Peli (2020) 1080p WEB-DL", 3 * GiB))
    assert eu.already_yours_on(conn, {**source, "adoptada_qbit_hash": None}, "mnv") is None


def test_already_yours_on_reads_qbittorrent_once_per_request(conn, monkeypatch, tmp_path, enqueue):
    """«Subir también a…» asks this for every upload and tracker: with one memo, qBittorrent's list is read and
    indexed by content once, and each upload's record looked up once, however many pairs are asked."""
    from emuwarez_uploadrr.services import seeding_qbit
    _item, path = _ready(conn, monkeypatch, tmp_path)
    eu.also_upload(conn, [("emu", 101)], ["nobs"])
    source, copy = _jobs(conn)
    conn.execute("UPDATE upload_jobs SET status = 'completed', result_torrent_id = '77', prepared_path = ? WHERE id = ?",
                 (str(path), copy["id"]))
    conn.commit()
    copy = dict(conn.execute("SELECT * FROM upload_jobs WHERE id = ?", (copy["id"],)).fetchone())
    _qbit(monkeypatch, _torrent(path, 3 * GiB),
          {**_torrent(path, 3 * GiB, tracker=f"{obtener('mnv').url}/announce/x"), "hash": "b" * 40})
    real, reads, lookups = seeding_qbit.torrent_list, [], []
    monkeypatch.setattr(seeding_qbit, "torrent_list", lambda c: reads.append(1) or real(c))
    real_adopted = eu.adopted_of
    monkeypatch.setattr(eu, "adopted_of", lambda c, j: lookups.append(j["id"]) or real_adopted(c, j))
    memo: dict = {}
    _read(conn, "emu", (101, "Peli (2020) 1080p WEB-DL", 3 * GiB))
    set_setting(conn, "ttr.username", "GRUPO")
    _read(conn, "ttr", (7, "Otra cosa", 3 * GiB))
    queries: list[str] = []
    conn.set_trace_callback(lambda q: queries.append(q) if "emu_mis_torrents" in q else None)
    for job in (source, copy, source):
        assert eu.already_yours_on(conn, job, "mnv", memo) == "Ya lo tienes subido a Milnueve."
        assert eu.already_yours_on(conn, job, "ttr", memo) is None
    conn.set_trace_callback(None)
    assert len(reads) == 1 and sorted(lookups) == sorted([source["id"], copy["id"]])
    # Your upload made outside, and your uploads on Torrenteros, read once each for the whole request.
    assert len(queries) == 2, queries
    # And the callers share one: the list of «Subir también a…» and a send to several trackers.
    from emuwarez_uploadrr.services import also_upload as also
    for tracker in ("ttr", "mnv"):
        set_setting(conn, f"{tracker}.api_key", "clave")
    conn.commit()
    reads.clear()
    assert also.candidates(conn) and len(reads) == 1
    reads.clear()
    out = also.also_upload(conn, [source["id"], copy["id"]], ["ttr", "mnv"])
    assert [r["motivo"] for r in out["resultados"] if r["tracker"] == "mnv"] == ["Ya lo tienes subido a Milnueve."] * 2
    assert len(reads) == 1


def test_two_requests_that_adopt_the_same_upload_do_not_delete_it_from_each_other(conn, monkeypatch, tmp_path, enqueue):
    """The other request adopts the record with the very same values between this one's adoption and its end: this one
    finishes first, queues nothing and must not delete it; the last to finish does."""
    from emuwarez_uploadrr.services import mkv_remux
    _ready(conn, monkeypatch, tmp_path)
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda path: {"ok": True, "data": {"tracks": [
        {"id": 0, "type": "audio", "properties": {"language": "und"}}]}})
    adopt, seen = eu._adopt_row, []

    def then_another_request(c, row, **kw):
        out = adopt(c, row, **kw)
        seen.append((adopt(c, row), row))
        return out
    monkeypatch.setattr(eu, "_adopt_row", then_another_request)

    out = eu.also_upload(conn, [("emu", 101)], ["nobs"])

    ((job_id, status, _why), row), = seen
    assert status == eu.REUSED and out["encolados"] == 0
    assert out["resultados"][0]["job_id"] is None  # the other request may delete it: this answer doesn't name it
    assert [j["id"] for j in _jobs(conn)] == [job_id]  # the other request can still copy from it
    eu._settle_adopted(conn, job_id, row, queued=False)
    assert _jobs(conn) == [] and not eu._ADOPTING


def test_a_send_that_could_not_settle_its_record_stops_counting_as_using_it(conn, monkeypatch, tmp_path, enqueue):
    """Settling fails at its first commit: the record stays, and the next send that uses it can still delete it."""
    _ready(conn, monkeypatch, tmp_path)
    row = _only(eu.report(conn))
    job_id, _status, _why = eu._adopt_row(conn, row)

    class Broken:
        def commit(self):
            raise sqlite3.OperationalError("disk I/O error")
    with pytest.raises(sqlite3.OperationalError):
        eu._settle_adopted(Broken(), job_id, row, queued=False)
    assert not eu._ADOPTING and [j["id"] for j in _jobs(conn)] == [job_id]

    assert eu._adopt_row(conn, row)[:2] == (job_id, eu.REUSED)
    eu._settle_adopted(conn, job_id, row, queued=False)
    assert _jobs(conn) == []

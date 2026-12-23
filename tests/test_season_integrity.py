"""The integrity step of a season pack: one bad episode stops the upload, and the error names it.

Without this check an incomplete or damaged pack would reach the tracker."""
from __future__ import annotations

import json

import pytest

from emuwarez_uploadrr.database import connect, db_path, init_db
from emuwarez_uploadrr.services import media_info_service, mkv_remux, upload_queue
from emuwarez_uploadrr.services.settings import set_setting


@pytest.fixture
def db_conn(isolated_db):
    conn = connect(db_path())
    init_db(conn)
    yield conn
    conn.close()


@pytest.fixture
def pack(db_conn, tmp_path, monkeypatch):
    """A season with three episodes on disk, inside the allowed folder, and an upload of it being prepared. MediaInfo
    and mkvmerge answer well unless a test changes `unreadable` / `broken`."""
    folder = tmp_path / "media"
    folder.mkdir()
    set_setting(db_conn, "uploadrr.allowed_roots", json.dumps([str(folder)]))

    def item(kind, title, **fields):
        values = {"item_type": kind, "title": title, "local_status": "Disponible", "request_status": "Sin petición",
                  **fields}
        return db_conn.execute(f"INSERT INTO library_items ({', '.join(values)}) "
                               f"VALUES ({', '.join('?' * len(values))})", tuple(values.values())).lastrowid

    season = item("season", "Serie - Temporada 1", parent_id=item("series", "Serie"), season_number=1)
    files = []
    for n in (1, 2, 3):
        file = folder / f"Serie.S01E0{n}.mkv"
        file.write_bytes(b"mkv")
        item("episode", f"Serie S01E0{n}", parent_id=season, season_number=1, episode_number=n, path=str(file))
        files.append(file)
    job = db_conn.execute(
        "INSERT INTO upload_jobs (library_item_id, title, path, status, stage, created_at, updated_at) "
        "VALUES (?, 'Serie S01', '', 'preparing', 'verificacion_presubida', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (season,)).lastrowid
    db_conn.commit()

    unreadable, broken = set(), set()
    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: True)
    monkeypatch.setattr(media_info_service, "read_media_info_summary",
                        lambda path, *a, **k: None if path in unreadable else {"video": {}})
    monkeypatch.setattr(mkv_remux, "check_mkvmerge_available", lambda: {"available": True})
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda path: (
        {"ok": False, "error": "no tracks"} if path in broken else {"ok": True, "data": {}}))

    class Pack:
        def check(self):
            """(whether the upload goes on, its status, its error message)"""
            ok = upload_queue._check_season_integrity(job, season, conn=db_conn)
            row = db_conn.execute("SELECT status, error_message FROM upload_jobs WHERE id = ?", (job,)).fetchone()
            return ok, row["status"], row["error_message"]

    p = Pack()
    p.conn, p.season, p.files, p.folder, p.unreadable, p.broken = db_conn, season, files, folder, unreadable, broken
    return p


def _stops(pack, *said: str) -> None:
    ok, status, message = pack.check()
    assert (ok, status) == (False, "failed")
    for text in said:
        assert text in message


def test_a_sound_pack_goes_on(pack):
    assert pack.check() == (True, "preparing", None)


def test_an_episode_that_is_gone_stops_the_pack(pack):
    pack.files[1].unlink()
    _stops(pack, "capítulo 2 no es accesible", str(pack.files[1]))


def test_an_episode_without_a_path_stops_the_pack(pack):
    pack.conn.execute("UPDATE library_items SET path = NULL WHERE episode_number = 3")
    pack.conn.commit()
    _stops(pack, "capítulo 3 no es accesible", "(sin ruta)")


def test_an_episode_outside_the_allowed_folders_stops_the_pack(pack, tmp_path):
    outside = tmp_path / "other" / "Serie.S01E02.mkv"
    outside.parent.mkdir()
    outside.write_bytes(b"mkv")
    pack.conn.execute("UPDATE library_items SET path = ? WHERE episode_number = 2", (str(outside),))
    pack.conn.commit()
    _stops(pack, "capítulo 2 está fuera de los allowed_roots", str(outside))


def test_a_link_to_a_file_outside_the_allowed_folders_stops_the_pack(pack, tmp_path):
    outside = tmp_path / "secret.mkv"
    outside.write_bytes(b"mkv")
    pack.files[1].unlink()
    pack.files[1].symlink_to(outside)
    _stops(pack, "capítulo 2 está fuera de los allowed_roots")


def test_an_episode_mediainfo_cannot_read_stops_the_pack(pack):
    pack.unreadable.add(str(pack.files[2]))
    _stops(pack, "MediaInfo no pudo leer el archivo del capítulo 3")


def test_an_episode_mkvtoolnix_cannot_read_stops_the_pack(pack):
    pack.broken.add(str(pack.files[0]))
    _stops(pack, "mkvtoolnix no pudo leer el archivo del capítulo 1", "no tracks")


def test_a_season_with_nothing_available_stops(pack):
    pack.conn.execute("UPDATE library_items SET local_status = 'Falta' WHERE item_type = 'episode'")
    pack.conn.commit()
    _stops(pack, "no tiene ningún episodio disponible")

"""Naming behaviour that breaking the code on purpose showed no test was watching."""
from __future__ import annotations

import json
import sqlite3

import pytest

from emuwarez_uploadrr.database import connect, db_path, init_db
from emuwarez_uploadrr.services import media_info_service, tmdb_titles, upload_folder
from emuwarez_uploadrr.services import nomenclature as nom
from tests.test_nomenclature_sin_mediainfo import movie  # noqa: F401 (fixture)

_SHARED_FIXTURES = (movie,)


@pytest.fixture
def conn(isolated_db, monkeypatch):
    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: False)
    conn = connect(db_path())
    init_db(conn)
    yield conn
    conn.close()


@pytest.fixture
def uploads_root(tmp_path, monkeypatch):
    root = tmp_path / "uploads"
    root.mkdir()
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(root))
    return root


def _item(conn, path, **columns) -> int:
    data = {"item_type": "movie", "title": "Peli", "year": 2020, "local_status": "Disponible",
            "request_status": "Sin petición", "path": str(path), "resolution": "1080p", "source": "BluRay",
            "video_codec": "AVC", **columns}
    item = conn.execute(f"INSERT INTO library_items ({', '.join(data)}) VALUES ({', '.join('?' * len(data))})",
                        list(data.values())).lastrowid
    conn.commit()
    return item


def _file(folder, name="Peli.2020.1080p.BluRay.mkv"):
    folder.mkdir(exist_ok=True)
    f = folder / name
    f.write_bytes(b"video")
    return f


def test_without_a_saved_tag_the_name_carries_the_factory_one(conn):
    conn.execute("DELETE FROM settings WHERE key = 'default_release_tag'")
    conn.execute("DELETE FROM app_state WHERE key IN ('release_tag', 'default_release_tag')")
    conn.commit()
    assert nom.tag_por_defecto([None], conn=conn) == "EMUWAREZ"


def test_the_notice_about_the_tmdb_title_reaches_the_proposal(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(tmdb_titles, "resolve_localized_title", lambda *_a: ("Peli", "TMDb no responde"))
    proposal = nom.build_nomenclature_proposal(_item(conn, _file(tmp_path / "media")), conn=conn)
    assert "TMDb no responde" in json.loads(proposal["warnings_json"])


@pytest.mark.parametrize("columns, series_title", [
    ({}, None), ({"item_type": "episode", "season_number": 1, "episode_number": 1}, "Peli")])
def test_only_episodes_and_seasons_have_a_series_title(conn, tmp_path, columns, series_title):
    proposal = nom.build_nomenclature_proposal(_item(conn, _file(tmp_path / "media"), **columns), conn=conn)
    assert proposal["series_title"] == series_title


def test_the_current_name_is_known_even_if_the_file_cannot_be_reached(conn):
    proposal = nom.build_nomenclature_proposal(_item(conn, "/no/llega/Peli.2020.mkv"), conn=conn)
    assert proposal["current_name"] == "Peli.2020.mkv"


def test_the_proposed_path_keeps_the_folder_and_the_extension(conn, tmp_path):
    f = _file(tmp_path / "media")
    proposal = nom.build_nomenclature_proposal(_item(conn, f), conn=conn)
    assert proposal["proposed_path"] == str(f.parent / (proposal["proposed_filename"] + ".mkv"))


def test_a_name_saved_by_hand_cannot_slip_in_while_an_automatic_one_is_replaced(conn, tmp_path):
    item = _item(conn, _file(tmp_path / "media"))
    old = nom.build_nomenclature_proposal(item, conn=conn)
    other = sqlite3.connect(db_path(), timeout=0)
    outcomes = []

    def try_to_write(sql):
        if sql.lstrip().startswith("SELECT * FROM nomenclature_proposals WHERE library_item_id") and not outcomes:
            try:
                other.execute("UPDATE nomenclature_proposals SET proposed_title = 'a mano'")
                outcomes.append("written")
            except sqlite3.OperationalError as e:
                outcomes.append(str(e))
            finally:
                other.rollback()

    conn.set_trace_callback(try_to_write)
    try:
        nom.save_nomenclature_proposal({**old, "library_item_id": item}, conn=conn, reemplaza=old["id"])
    finally:
        conn.set_trace_callback(None)
        other.close()
    assert outcomes == ["database is locked"]


def test_the_plan_for_a_library_file_gives_no_destination(conn, tmp_path, uploads_root):
    plan = nom.build_nomenclature_apply_plan(_item(conn, _file(tmp_path / "media")), conn=conn)
    assert plan["status"] == "ready" and plan["renombrable"] is False
    assert plan["destination_path"] is None and plan["raw_destination_path"] is None


def test_a_file_that_is_not_renamed_is_never_reported_as_applied(conn, tmp_path, uploads_root):
    item = _item(conn, _file(tmp_path / "media"))
    result = nom.apply_nomenclature_proposal(item, dry_run=False, apply=True, confirmation=nom.CONFIRMATION_TOKEN,
                                             conn=conn)
    assert (result["status"], result["apply"], result["dry_run"]) == ("blocked", False, True)


def test_a_rename_the_library_cannot_record_is_a_failure_and_leaves_no_open_write(conn, uploads_root):
    f = _file(uploads_root)
    item = _item(conn, f)
    conn.execute("CREATE TRIGGER no_se_puede BEFORE UPDATE OF nomenclature_applied_at ON library_items "
                 "BEGIN SELECT RAISE(FAIL, 'disco lleno'); END")
    conn.commit()
    result = nom.renombrar_en_subidas(item, str(f), str(uploads_root / "Nuevo.mkv"), conn=conn, dry_run=False)
    assert result["status"] == "failed" and "disco lleno" in result["errors"][-1]
    assert (uploads_root / "Nuevo.mkv").exists()
    assert conn.in_transaction is False


def test_a_name_edited_by_hand_keeps_its_internal_title(conn, tmp_path):
    item = _item(conn, _file(tmp_path / "media"))
    nom.save_manual_nomenclature_fields(item, {"title": "Peli"}, {"torrent_name": "Peli 2020",
                                                                  "internal_mkv_title": "Peli.2020-GRUPO"}, conn=conn)
    assert nom.get_latest_nomenclature_proposal(item, conn=conn)["internal_mkv_title"] == "Peli.2020-GRUPO"


def test_a_name_built_while_mediainfo_failed_is_not_the_one_applied(movie, uploads_root, monkeypatch):  # noqa: F811
    conn, item, reads = movie
    degraded = nom.build_nomenclature_proposal(item, conn=conn)
    assert nom.sin_mediainfo(degraded)
    reads["ok"] = True
    # Radarr's columns already match the file, so the refresh finds nothing to correct and rebuilds no name.
    monkeypatch.setattr(nom, "_refresh_media_info_from_real_file", lambda *_a, **_k: None)
    nom.build_nomenclature_apply_plan(item, conn=conn)
    latest = nom.get_latest_nomenclature_proposal(item, conn=conn)
    assert latest["id"] != degraded["id"] and not nom.sin_mediainfo(latest)

"""The group a tracker that names the upload itself (trackers.NAMING_UPLOADRR) gets: sent as `-g`/`-g0`, never
guessed by Uploadrr from the eMuwarez-style file name, and never the stock EMUWAREZ tag on someone else's release."""
from __future__ import annotations

import json

import pytest

from emuwarez_uploadrr.services import trackers
from emuwarez_uploadrr.services import upload_queue as uq
from emuwarez_uploadrr.services.tracker_rules import group_reason, uploadrr_group
from emuwarez_uploadrr.services.uploadrr_contract import build_uploadrr_emu_command


@pytest.fixture
def db_conn(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    yield conn
    conn.close()


def _item(conn, group=None, item_type="movie", parent_id=None) -> dict:
    conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, path,
                                      size_bytes, audio_languages, release_group, parent_id, updated_at)
           VALUES (?, 'X', 'Disponible', 'Sin petición', 'N/A', '/data/x.mkv', 100, 'eng', ?, ?, CURRENT_TIMESTAMP)""",
        (item_type, group, parent_id))
    conn.commit()
    return dict(conn.execute("SELECT * FROM library_items ORDER BY id DESC LIMIT 1").fetchone())


def _cmd(**kw):
    return build_uploadrr_emu_command(python_path="python", uploadrr_script_path="upload.py",
                                      prepared_path="/data/uploads/x.mkv", torrent_name=None, category="movie",
                                      tracker="DARK", **kw)


def test_the_command_sends_the_group_or_none():
    assert _cmd(grupo="GRUPO")[-2:] == ["-g", "GRUPO"]
    assert _cmd(grupo="")[-1] == "-g0"
    assert "-g" not in _cmd() and "-g0" not in _cmd()


def test_the_stock_tag_on_a_file_without_it_goes_without_group(db_conn):
    assert uploadrr_group(db_conn, _item(db_conn), "EMUWAREZ") == ""
    assert uploadrr_group(db_conn, _item(db_conn), "emuwarez") == ""
    assert uploadrr_group(db_conn, _item(db_conn), None) == ""
    # The file's own group, or the stock tag when the file really carries it, stay.
    assert uploadrr_group(db_conn, _item(db_conn, "GRUPO"), "GRUPO") == "GRUPO"
    assert uploadrr_group(db_conn, _item(db_conn, "EMUWAREZ"), "EMUWAREZ") == "EMUWAREZ"


def test_a_pack_keeps_the_stock_tag_only_if_an_episode_carries_it(db_conn):
    season = _item(db_conn, item_type="season")
    _item(db_conn, None, "episode", season["id"])
    assert uploadrr_group(db_conn, season, "EMUWAREZ") == ""
    _item(db_conn, "EMUWAREZ", "episode", season["id"])
    assert uploadrr_group(db_conn, season, "EMUWAREZ") == "EMUWAREZ"


def test_onlyencodes_wants_a_group_on_encodes():
    oe = trackers.obtener("oe")
    assert "grupo" in group_reason(oe, "encode", "")
    assert group_reason(oe, "encode", "GRUPO") is None
    assert group_reason(oe, "webdl", "") is None
    assert group_reason(trackers.obtener("dark"), "encode", "") is None


def _job(conn, item_id, tracker):
    cur = conn.execute(
        """INSERT INTO upload_jobs (library_item_id, status, stage, title, path, tracker, created_at, updated_at)
           VALUES (?, 'queued', 'queued', 'X', '', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""", (item_id, tracker))
    conn.commit()
    return cur.lastrowid


def _saved(conn, job_id):
    return json.loads(conn.execute("SELECT uploadrr_command_json FROM upload_jobs WHERE id = ?",
                                   (job_id,)).fetchone()[0] or "null")


@pytest.mark.parametrize("tracker, grupo, tag, flags", [
    ("dark", "EMUWAREZ", "", ["-g0"]),
    ("dark", "GRUPO", "GRUPO", ["-g", "GRUPO"]),
    ("lt", "", "", ["-g0"]),
])
def test_ready_job_stores_the_group_for_uploadrr_named_trackers(db_conn, tracker, grupo, tag, flags):
    job_id = _job(db_conn, _item(db_conn)["id"], tracker)
    preview = {"runtime_type": "uploadrr_emu", "release_format": "WEB-DL", "command_args": ["python", "upload.py"]}
    assert uq._marcar_lista(job_id, preview, db_conn, grupo=grupo, tracker=tracker)
    saved = _saved(db_conn, job_id)
    assert saved["tag"] == tag and saved["command_args"][2:] == flags


def test_an_emuwarez_job_has_no_group_flag(db_conn):
    job_id = _job(db_conn, _item(db_conn)["id"], "emu")
    preview = {"runtime_type": "uploadrr_emu", "release_format": "WEB-DL", "command_args": ["python", "upload.py"]}
    assert uq._marcar_lista(job_id, preview, db_conn, grupo="EMUWAREZ")
    assert "tag" not in _saved(db_conn, job_id) and _saved(db_conn, job_id)["command_args"] == ["python", "upload.py"]


def test_an_onlyencodes_encode_without_group_fails_before_launch(db_conn):
    job_id = _job(db_conn, _item(db_conn)["id"], "oe")
    preview = {"runtime_type": "uploadrr_emu", "release_format": "BluRay", "command_args": ["python", "upload.py"]}
    assert not uq._marcar_lista(job_id, preview, db_conn, grupo="EMUWAREZ", tracker="oe")
    fila = db_conn.execute("SELECT status, error_message FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
    assert fila["status"] == "failed" and "OnlyEncodes+" in fila["error_message"]


def test_rules_refuse_an_onlyencodes_encode_without_group(db_conn):
    from emuwarez_uploadrr.services.tracker_rules import rules_for_upload
    movie = {"item_type": "movie", "audio_languages": "eng", "original_language": "English", "resolution": "1080p",
             "quality": "Bluray-1080p", "path": "/data/Movie.2024.1080p.BluRay.x264.mkv"}
    reglas = rules_for_upload(db_conn, movie, "oe")
    assert not reglas.permitido and "grupo" in reglas.motivo
    assert rules_for_upload(db_conn, {**movie, "release_group": "GRUPO"}, "oe").permitido
    assert rules_for_upload(db_conn, {**movie, "quality": "WEBDL-1080p",
                                      "path": "/data/Movie.2024.1080p.WEB-DL.mkv"}, "oe").permitido

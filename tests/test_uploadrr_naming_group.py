"""The group a tracker that names the upload itself (trackers.NAMING_UPLOADRR) gets: sent as `-g`/`-g0`, never
guessed by Uploadrr from the eMuwarez-style file name, and never the stock EMUWAREZ tag on someone else's release."""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from emuwarez_uploadrr.services import trackers
from emuwarez_uploadrr.services import upload_queue as uq
from emuwarez_uploadrr.services.tracker_rules import Rules, group_reason, uploadrr_group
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


@pytest.fixture
def web_only_group(monkeypatch):
    for key in ("dark", "oe", "ihd"):
        site = replace(trackers.obtener(key), group_only_types=(("GRUPO", ("webdl",)),))
        monkeypatch.setitem(trackers.TRACKERS, key, site)


@pytest.mark.parametrize("tracker", ["dark", "oe", "ihd"])
def test_group_only_allowed_for_webdl(db_conn, tracker, web_only_group):
    from emuwarez_uploadrr.services.tracker_rules import rules_for_upload
    movie = {"item_type": "movie", "audio_languages": "eng", "original_language": "English", "resolution": "1080p",
             "path": "/data/Movie.2024.1080p.BluRay.x264.mkv", "release_group": "gRuPo"}
    refused = rules_for_upload(db_conn, movie, tracker)
    assert not refused.permitido
    assert refused.motivo == f"{trackers.obtener(tracker).nombre} solo admite releases del grupo gRuPo de estos tipos: webdl."
    assert rules_for_upload(db_conn, movie, tracker, proposal={"source": "WEB-DL"}).permitido
    assert rules_for_upload(db_conn, movie, tracker, tag="OTRO").permitido
    web = {**movie, "path": "/data/Movie.2024.1080p.WEB-DL.mkv", "release_group": None}
    assert rules_for_upload(db_conn, web, tracker, tag="GRUPO").permitido


@pytest.mark.parametrize("group", ["grupo", " Grupo "])
def test_ihd_only_accepts_these_groups_for_full_discs(group):
    tracker = replace(trackers.obtener("ihd"), group_only_types=(("GRUPO", ("disc",)),))
    assert group_reason(tracker, "disc", group) is None
    assert "disc" in group_reason(tracker, "remux", group)
    assert "disc" in group_reason(tracker, None, group)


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


def test_dark_checks_group_again_before_launch(db_conn, web_only_group):
    job_id = _job(db_conn, _item(db_conn)["id"], "dark")
    preview = {"runtime_type": "uploadrr_emu", "release_format": "BluRay", "command_args": ["python", "upload.py"]}
    assert not uq._marcar_lista(job_id, preview, db_conn, grupo="GRUPO", tracker="dark")
    assert _saved(db_conn, job_id) is None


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


def test_an_unavailable_episode_does_not_keep_the_stock_tag(db_conn):
    season = _item(db_conn, item_type="season")
    _item(db_conn, None, "episode", season["id"])
    db_conn.execute("UPDATE library_items SET release_group = 'EMUWAREZ', local_status = 'Falta' WHERE id = ?",
                    (_item(db_conn, None, "episode", season["id"])["id"],))
    db_conn.commit()
    assert uploadrr_group(db_conn, season, "EMUWAREZ") == ""


def test_a_command_stored_before_the_tag_gets_it_from_the_applied_name(db_conn):
    from emuwarez_uploadrr.services.upload_execution.consultas import _grupo_uploadrr
    item = _item(db_conn)
    job = {"library_item_id": item["id"], "nomenclature_snapshot_json": json.dumps({"release_tag": "EMUWAREZ"})}
    assert _grupo_uploadrr(job, {}, db_conn) == ""
    job["nomenclature_snapshot_json"] = json.dumps({"release_tag": "GRUPO"})
    assert _grupo_uploadrr(job, {}, db_conn) == "GRUPO"
    assert _grupo_uploadrr(job, {"tag": ""}, db_conn) == ""


def test_an_onlyencodes_encode_pack_without_group_is_refused(db_conn, monkeypatch):
    from emuwarez_uploadrr.services import season_pack
    from emuwarez_uploadrr.services.tracker_rules import rules_for_upload
    episodios = [{"id": n, "episode_number": n, "local_status": "Disponible", "release_group": None,
                  "resolution": "1080p"} for n in (1, 2)]
    monkeypatch.setattr(season_pack, "_get_season_episodes", lambda *_a, **_k: episodios)
    monkeypatch.setattr(season_pack, "reglas_del_pack", lambda *_a, **_k: Rules(True, "ok", None))
    season = {"id": 999, "item_type": "season"}
    reglas = rules_for_upload(db_conn, season, "oe", proposal={"source": "BluRay"})
    assert not reglas.permitido and "grupo" in reglas.motivo
    assert rules_for_upload(db_conn, season, "oe", proposal={"source": "BluRay"}, tag="GRUPO").permitido
    assert rules_for_upload(db_conn, season, "oe", proposal={"source": "WEB-DL"}).permitido


def test_a_pack_checks_the_group_and_source_the_plan_uses(db_conn, monkeypatch, web_only_group):
    """A season proposal saved by a plain preview is not the pack's choice: like build_season_pack_plan, the pack goes
    out with its episodes' main group and Source."""
    from emuwarez_uploadrr.services import season_pack, tracker_rules
    from emuwarez_uploadrr.services.tracker_rules import rules_for_upload
    episodios = [{"id": n, "episode_number": n, "local_status": "Disponible", "release_group": g, "resolution": "1080p"}
                 for n, g in ((1, "OTRO"), (2, "OTRO"))]
    fuentes = {1: "BluRay", 2: "WEB-DL", 3: "WEB-DL"}
    monkeypatch.setattr(season_pack, "_get_season_episodes", lambda *_a, **_k: episodios)
    monkeypatch.setattr(season_pack, "reglas_del_pack", lambda *_a, **_k: Rules(True, "ok", None))
    monkeypatch.setattr(tracker_rules, "_proposal", lambda _c, it: (
        {"release_tag": "EMUWAREZ", "source": "BluRay"} if it["id"] == 999 else {"source": fuentes[it["id"]]}))
    season = {"id": 999, "item_type": "season"}
    assert rules_for_upload(db_conn, season, "oe").permitido  # OTRO, not the saved EMUWAREZ
    episodios[:] = [{**e, "release_group": None} for e in episodios] + [
        {"id": 3, "episode_number": 3, "local_status": "Disponible", "release_group": None, "resolution": "1080p"}]
    assert rules_for_upload(db_conn, season, "oe").permitido  # WEB-DL by majority: no group needed
    assert not rules_for_upload(db_conn, season, "dark", tag="GRUPO", source_override="BluRay").permitido
    assert rules_for_upload(db_conn, season, "dark", tag="GRUPO", source_override="WEB-DL").permitido
    assert not rules_for_upload(db_conn, season, "dark", tag="GRUPO", source_override="WEB-DL",
                                proposal={"source": "BluRay"}).permitido
    assert not rules_for_upload(db_conn, season, "oe", proposal={"source": "BluRay"}).permitido


@pytest.mark.parametrize(("name", "allowed"), [("Serie.S01E0{n}.1080p.WEB-DL-GRUPO", True), ("Serie.S01E0{n}.1080p.BluRay-GRUPO", False)])
def test_a_pack_without_saved_proposals_takes_the_source_of_its_files(db_conn, web_only_group, monkeypatch, name, allowed):
    from emuwarez_uploadrr.services import season_pack
    from emuwarez_uploadrr.services.tracker_rules import rules_for_upload
    monkeypatch.setattr(season_pack, "reglas_del_pack", lambda *_a, **_k: Rules(True, "ok", None))
    season = _item(db_conn, item_type="season")
    for n in (1, 2):
        episode = _item(db_conn, "GRUPO", "episode", season["id"])
        db_conn.execute("UPDATE library_items SET path = ?, season_number = 1, episode_number = ?, resolution = '1080p' "
                        "WHERE id = ?", (f"/data/{name.format(n=n)}.mkv", n, episode["id"]))
    db_conn.commit()
    for tracker in ("dark", "oe", "ihd"):
        assert rules_for_upload(db_conn, season, tracker).permitido is allowed


def test_rules_take_the_group_of_the_chosen_tag(db_conn):
    from emuwarez_uploadrr.services.tracker_rules import rules_for_upload
    movie = {"item_type": "movie", "audio_languages": "eng", "original_language": "English", "resolution": "1080p",
             "quality": "Bluray-1080p", "path": "/data/Movie.2024.1080p.BluRay.x264.mkv"}
    assert rules_for_upload(db_conn, movie, "oe", tag="GRUPO").permitido
    assert rules_for_upload(db_conn, movie, "oe", proposal={"release_tag": "GRUPO"}).permitido


def test_a_tracker_hidden_from_uploads_is_still_read(db_conn, monkeypatch):
    monkeypatch.setattr(trackers, "tiene_clave", lambda _c, t: t.id == "lt")
    assert trackers.LT in trackers.with_key(db_conn) and trackers.LT not in trackers.para_subir(db_conn)


def test_an_older_retry_gets_the_group_from_the_job_it_retries(db_conn):
    from emuwarez_uploadrr.services.upload_execution.consultas import _grupo_uploadrr
    item = _item(db_conn, "GRUPO")
    original = _job(db_conn, item["id"], "dark")
    db_conn.execute("UPDATE upload_jobs SET nomenclature_snapshot_json = ? WHERE id = ?",
                    (json.dumps({"release_tag": "GRUPO"}), original))
    retry = _job(db_conn, item["id"], "dark")
    db_conn.execute("UPDATE upload_jobs SET retry_of_job_id = ? WHERE id = ?", (original, retry))
    db_conn.commit()
    job = dict(db_conn.execute("SELECT * FROM upload_jobs WHERE id = ?", (retry,)).fetchone())
    assert _grupo_uploadrr(job, {}, db_conn) == "GRUPO"


def test_a_copy_keeps_the_group_of_the_source_uploads_name(db_conn):
    """«Subir también a…» reuses the source upload's file: a proposal saved since with another group doesn't count."""
    item = _item(db_conn, "GRUPO")
    fuente = _job(db_conn, item["id"], "emu")
    copia = _job(db_conn, item["id"], "dark")
    db_conn.execute("UPDATE upload_jobs SET copia_de_job_id = ?, nomenclature_snapshot_json = ? WHERE id = ?",
                    (fuente, json.dumps({"release_tag": "GRUPO"}), copia))
    db_conn.commit()
    preview = {"runtime_type": "uploadrr_emu", "release_format": "WEB-DL", "command_args": ["python", "upload.py"]}
    assert uq._marcar_lista(copia, preview, db_conn, grupo="OTRO", tracker="dark")
    assert _saved(db_conn, copia)["tag"] == "GRUPO"

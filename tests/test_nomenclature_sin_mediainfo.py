"""A name built while MediaInfo couldn't read the file (a timeout on a sleeping disk) takes its audio from
Radarr/Sonarr's single codec string, which can name the wrong track. It is not reused, and an upload doesn't apply it."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.services import media_info_service
from emuwarez_uploadrr.services import nomenclature as nom
from emuwarez_uploadrr.services import upload_queue as uq

_INFO = {"media": {"track": [
    {"@type": "General"},
    {"@type": "Video", "Format": "AVC", "Width": "1920", "Height": "1080"},
    {"@type": "Audio", "Format": "E-AC-3", "Channels": "6", "Language": "es"},
]}}


@pytest.fixture
def movie(isolated_db, monkeypatch):
    """A film Radarr says is «DD+ / TrueHD Atmos», whose file has a single Spanish DD+ 5.1 track. `reads` says
    whether MediaInfo answers."""
    f = isolated_db / "Peli.2020.1080p.BluRay.mkv"
    f.write_bytes(b"video")
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    item_id = conn.execute(
        "INSERT INTO library_items (item_type, title, year, local_status, request_status, path, audio_codec, "
        "audio_languages, audio_channels, video_codec) VALUES ('movie', 'Peli', 2020, 'Disponible', 'Sin petición', "
        "?, 'DD+ / TrueHD Atmos', 'spa', '7.1', 'AVC')", (str(f),)).lastrowid
    conn.commit()
    reads = {"ok": False}

    def run_mediainfo_json(path):
        if not reads["ok"]:
            raise TimeoutError("timed out after 120 s")
        return _INFO

    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: True)
    monkeypatch.setattr(media_info_service.media_probe, "run_mediainfo_json", run_mediainfo_json)
    yield conn, item_id, reads
    conn.close()


def test_nomenclature_without_mediainfo_is_rebuilt_next_time(movie):
    conn, item_id, reads = movie
    degraded = nom.build_nomenclature_proposal(item_id, conn=conn)
    assert json.loads(degraded["raw_json"])["mediainfo_ok"] is False
    assert nom.sin_mediainfo(degraded)
    assert any("Sin MediaInfo" in w for w in json.loads(degraded["warnings_json"]))

    reads["ok"] = True
    again = nom.build_nomenclature_proposal(item_id, conn=conn)
    assert again["id"] != degraded["id"]
    assert json.loads(again["raw_json"])["mediainfo_ok"] is True
    assert "TrueHD" not in again["proposed_torrent_name"]
    assert "DD+ 5.1" in again["proposed_torrent_name"]
    # Built with MediaInfo, it is reused as before.
    assert nom.build_nomenclature_proposal(item_id, conn=conn)["id"] == again["id"]


def test_nomenclature_with_mediainfo_still_failing_is_rebuilt_each_time(movie):
    conn, item_id, _reads = movie
    first = nom.build_nomenclature_proposal(item_id, conn=conn)
    assert nom.build_nomenclature_proposal(item_id, conn=conn)["id"] != first["id"]


def test_nomenclature_without_the_binary_is_reused(movie, monkeypatch):
    """With no MediaInfo installed (a dev machine) another try can't do better."""
    conn, item_id, _reads = movie
    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: False)
    first = nom.build_nomenclature_proposal(item_id, conn=conn)
    assert json.loads(first["raw_json"])["mediainfo_ok"] is None and not nom.sin_mediainfo(first)
    assert nom.build_nomenclature_proposal(item_id, conn=conn)["id"] == first["id"]


def test_nomenclature_hand_edited_is_kept_without_mediainfo(movie):
    conn, item_id, _reads = movie
    nom.save_manual_nomenclature_fields(
        item_id, {"title": "Peli", "year": 2020, "resolution": "1080p", "source": "BluRay", "video_codec": "AVC",
                  "audio_summary": "ESP DD+ 5.1", "subs": None, "tag": "GRUPO"},
        {"torrent_name": "Peli a mano", "internal_mkv_title": "Peli.a.mano"}, conn=conn)
    kept = nom.build_nomenclature_proposal(item_id, conn=conn)
    assert kept["proposed_torrent_name"] == "Peli a mano"
    assert not nom.sin_mediainfo({**kept, "raw_json": json.dumps({"mediainfo_ok": False})})


def test_nomenclature_apply_plan_rebuilds_a_name_without_mediainfo(movie):
    conn, item_id, reads = movie
    degraded = nom.build_nomenclature_proposal(item_id, conn=conn)
    reads["ok"] = True
    plan = nom.build_nomenclature_apply_plan(item_id, conn=conn)
    assert plan["proposal"]["id"] != degraded["id"]
    assert not nom.sin_mediainfo(plan["proposal"])


def _trabajo_fijado(conn, item_id, proposal_id) -> int:
    job_id = conn.execute(
        "INSERT INTO upload_jobs (library_item_id, title, path, status, nomenclature_proposal_id, created_at, "
        "updated_at) VALUES (?, 'Peli', '/m/F.mkv', 'running', ?, 'now', 'now')", (item_id, proposal_id)).lastrowid
    conn.commit()
    return job_id


def test_nomenclature_queue_step_refuses_a_name_without_mediainfo(movie, monkeypatch):
    conn, item_id, _reads = movie
    failed: list[str] = []
    proposal = {"id": 5, "raw_json": json.dumps({"mediainfo_ok": False}), "fields_json": None}
    monkeypatch.setattr(nom, "build_nomenclature_apply_plan", lambda *a, **k: {
        "status": "ready", "proposal": proposal, "source_path": "/m/F.mkv", "nombre": "F.mkv"})
    from emuwarez_uploadrr.services import upload_execution
    monkeypatch.setattr(upload_execution, "append_upload_log", lambda *a, **k: None)
    monkeypatch.setattr(uq, "_fail", lambda job_id, message, **k: failed.append(message))
    job_id = _trabajo_fijado(conn, item_id, None)
    trabajo = uq._Trabajo(job_id=job_id, conn=conn, job={"nomenclature_proposal_id": None, "tracker": "emu"},
                          item={"id": 2, "item_type": "movie"}, item_id=2, is_season=False, overrides=None,
                          season_overrides={})
    assert uq._paso_nombre(trabajo) is False
    assert failed == ["No se pudo leer el MediaInfo del archivo y el nombre sacaría el audio y los subtítulos de "
                      "Radarr/Sonarr: reintenta la subida cuando el archivo responda, o edita el nombre a mano."]
    assert trabajo.ficheros == []


def test_nomenclature_queue_step_applies_the_proposal_pinned_after_the_job_was_loaded(movie, monkeypatch):
    """The preconditions step pins the proposal rebuilt once MediaInfo answers; the name step must use that one, not
    the degraded one the job held when it was loaded."""
    conn, item_id, reads = movie
    degraded = nom.build_nomenclature_proposal(item_id, conn=conn)
    job_id = _trabajo_fijado(conn, item_id, degraded["id"])
    reads["ok"] = True
    rebuilt = nom.build_nomenclature_proposal(item_id, conn=conn)
    conn.execute("UPDATE upload_jobs SET nomenclature_proposal_id = ? WHERE id = ?", (rebuilt["id"], job_id))
    conn.commit()
    pedidas: list = []
    real = nom.build_nomenclature_apply_plan

    def apply_plan(item, proposal_id=None, conn=None):
        pedidas.append(proposal_id)
        plan = real(item, proposal_id=proposal_id, conn=conn)
        assert not nom.sin_mediainfo(plan["proposal"])
        return {"status": "parada", "errors": ["parada aquí"]}  # stop before the files are touched

    monkeypatch.setattr(nom, "build_nomenclature_apply_plan", apply_plan)
    from emuwarez_uploadrr.services import upload_execution
    monkeypatch.setattr(upload_execution, "append_upload_log", lambda *a, **k: None)
    failed: list[str] = []
    monkeypatch.setattr(uq, "_fail", lambda job_id, message, **k: failed.append(message))
    trabajo = uq._Trabajo(job_id=job_id, conn=conn, job={"nomenclature_proposal_id": degraded["id"], "tracker": "emu"},
                          item={"id": item_id, "item_type": "movie"}, item_id=item_id, is_season=False,
                          overrides=None, season_overrides={})
    assert uq._paso_nombre(trabajo) is False
    assert pedidas == [rebuilt["id"]]
    assert failed == ["No se pudo aplicar la nomenclatura: parada aquí"]


def test_nomenclature_of_a_disc_image_is_not_judged_by_mediainfo(isolated_db, monkeypatch):
    """BDInfo reads an ISO's tracks at upload time: MediaInfo not reading the image must not block its upload."""
    iso = isolated_db / "Peli.2020.1080p.BluRay.iso"
    iso.write_bytes(b"\x00" * 4096)
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    item_id = conn.execute(
        "INSERT INTO library_items (item_type, title, year, local_status, request_status, path, audio_codec, "
        "audio_languages, audio_channels, video_codec) VALUES ('movie', 'Peli', 2020, 'Disponible', 'Sin petición', "
        "?, 'DTS-HD MA', 'spa', '5.1', 'AVC')", (str(iso),)).lastrowid
    conn.commit()

    def run_mediainfo_json(path):
        raise TimeoutError("timed out after 120 s")

    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: True)
    monkeypatch.setattr(media_info_service.media_probe, "run_mediainfo_json", run_mediainfo_json)
    try:
        proposal = nom.build_nomenclature_proposal(item_id, conn=conn)
        assert json.loads(proposal["raw_json"])["mediainfo_ok"] is None
        assert not nom.sin_mediainfo(proposal)
    finally:
        conn.close()


def test_nomenclature_of_a_disc_folder_on_a_windows_arr_is_not_judged_by_mediainfo(isolated_db, monkeypatch):
    """A Windows Radarr's `D:\\…\\BDMV\\STREAM\\00000.m2ts` is a disc once mapped: BDInfo reads it at upload time."""
    from emuwarez_uploadrr.services.settings import set_setting
    stream = isolated_db / "media" / "Peli (2020)" / "BDMV" / "STREAM"
    stream.mkdir(parents=True)
    (stream / "00000.m2ts").write_bytes(b"\x00" * 4096)
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    set_setting(conn, "library.path_mappings", json.dumps([{"from": "D:\\Media", "to": str(isolated_db / "media")}]))
    item_id = conn.execute(
        "INSERT INTO library_items (item_type, title, year, local_status, request_status, path, audio_codec, "
        "audio_languages, audio_channels, video_codec) VALUES ('movie', 'Peli', 2020, 'Disponible', 'Sin petición', "
        "?, 'DTS-HD MA', 'spa', '5.1', 'AVC')", ("D:\\Media\\Peli (2020)\\BDMV\\STREAM\\00000.m2ts",)).lastrowid
    conn.commit()

    def run_mediainfo_json(path):
        raise TimeoutError("timed out after 120 s")

    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: True)
    monkeypatch.setattr(media_info_service.media_probe, "run_mediainfo_json", run_mediainfo_json)
    try:
        proposal = nom.build_nomenclature_proposal(item_id, conn=conn)
        assert json.loads(proposal["raw_json"])["mediainfo_ok"] is None
        assert not nom.sin_mediainfo(proposal)
    finally:
        conn.close()


def test_nomenclature_saved_by_hand_while_mediainfo_reads_is_kept(movie, isolated_db, monkeypatch):
    """The rebuild of a name made without MediaInfo can take minutes (a sleeping disk): a name the user saves by hand
    meanwhile is the one that stays, not the rebuilt automatic one."""
    conn, item_id, reads = movie
    first = nom.build_nomenclature_proposal(item_id, conn=conn)
    assert nom.sin_mediainfo(first)

    manual_id = {}

    def run_mediainfo_json(path):
        # The editor saves a name, on its own connection, while the read is still running.
        ahora = datetime.now(timezone.utc).isoformat()
        editor = connect(isolated_db / "emuwarez_uploadrr.db")
        manual_id["id"] = editor.execute(
            "INSERT INTO nomenclature_proposals (library_item_id, status, proposed_torrent_name, proposed_filename, "
            "fields_json, raw_json, created_at, updated_at) VALUES (?, 'valid', 'Mi nombre', 'Mi.nombre', ?, '{}', ?, ?)",
            (item_id, json.dumps({"title": "Mi nombre"}), ahora, ahora)).lastrowid
        editor.commit()
        editor.close()
        return _INFO

    monkeypatch.setattr(media_info_service.media_probe, "run_mediainfo_json", run_mediainfo_json)
    kept = nom.build_nomenclature_proposal(item_id, conn=conn)
    assert kept["id"] == manual_id["id"]
    latest = nom.get_latest_nomenclature_proposal(item_id, conn=conn)
    assert latest["id"] == manual_id["id"] and latest["fields_json"]
    assert latest["status"] != "expired"
    # Nothing written for the rebuild: the first proposal and the manual one, nothing else.
    assert conn.execute("SELECT COUNT(*) FROM nomenclature_proposals WHERE library_item_id = ?",
                        (item_id,)).fetchone()[0] == 2
    assert not conn.in_transaction

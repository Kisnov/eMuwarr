"""A full Blu-ray ISO: its languages come from libbluray, and the queue doesn't ask MediaInfo for tracks it can't see."""
import subprocess

import pytest

from emuwarez_uploadrr.services import media_info_service, upload_execution, upload_queue


def _check(monkeypatch, tmp_path, name):
    media_file = tmp_path / name
    media_file.write_bytes(b"x")
    read = []
    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: True)
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda p: read.append(p) or None)
    monkeypatch.setattr(upload_execution, "append_upload_log", lambda *a, **k: None)
    monkeypatch.setattr(upload_queue, "_fuera_de_raices", lambda *a: False)
    monkeypatch.setattr(upload_queue, "_check_generic_upload_preconditions", lambda *a, **k: True)
    failures = []
    monkeypatch.setattr(upload_queue, "_fail", lambda job_id, reason: failures.append(reason))
    t = upload_queue._Trabajo(job_id=1, conn=None, job={}, item={"path": str(media_file)}, item_id=1, is_season=False,
                              overrides=None, season_overrides={})
    return upload_queue._paso_comprobar(t), read, failures


def test_an_iso_skips_mediainfo(monkeypatch, tmp_path):
    assert _check(monkeypatch, tmp_path, "Peli.iso") == (True, [], [])


def test_an_mkv_mediainfo_cant_read_still_fails(monkeypatch, tmp_path):
    ok, read, failures = _check(monkeypatch, tmp_path, "Peli.mkv")
    assert not ok and read == [str(tmp_path / "Peli.mkv")]
    assert failures == ["MediaInfo no pudo leer el fichero (posible corrupción)."]


# `bd_list_titles -l` output (libbluray, src/examples/list_titles.c); the main title counts from 1.
TITLES = (
    "Main title: 2\n"
    "index:   1 duration: 00:01:30 chapters:   1 angles:  1 clips:   1 (playlist: 00001.mpls) V:1 A:1  PG:0  IG:0  SV:0 SA:0\n"
    "\tAUD: eng \n"
    "index:   2 duration: 01:52:15 chapters:  16 angles:  1 clips:   1 (playlist: 00800.mpls) V:1 A:3  PG:2  IG:0  SV:0 SA:0\n"
    "\tAUD: spa eng spa \n"
    "\tPG : spa eng \n"
    "index:  12 duration: 01:52:15 chapters:  16 angles:  1 clips:   1 (playlist: 00801.mpls) V:1 A:1  PG:0  IG:0  SV:0 SA:0\n"
    "\tAUD: fre \n"
)


def test_an_iso_s_languages_come_from_its_main_title():
    assert media_info_service.main_title_languages(TITLES) == {
        "video_codec": None, "audio_codec": None, "audio_languages": "ESP / ENG", "subtitle_languages": "ESP / ENG"}
    no_subtitles = TITLES.replace("Main title: 2", "Main title: 1")
    assert media_info_service.main_title_languages(no_subtitles)["subtitle_languages"] is None
    assert media_info_service.main_title_languages("bd_open(/x.iso) failed\n") is None
    # libbluray prints each track as "%3.3s ": a track without a language is a blank field, not a missing one.
    blank = TITLES.replace("\tAUD: spa eng spa \n", "\tAUD: spa     \n")
    assert media_info_service.main_title_languages(blank)["audio_languages"] == "ESP / UND"


def test_an_iso_is_read_with_bd_list_titles_not_mediainfo(monkeypatch, tmp_path):
    iso = tmp_path / "Peli.iso"
    iso.write_bytes(b"x")
    calls = []

    def run(args, **_kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, TITLES, "")

    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: False)  # libbluray doesn't need it
    monkeypatch.setattr(media_info_service.subprocess, "run", run)
    monkeypatch.setattr(media_info_service.media_probe, "run_mediainfo_json", lambda p: pytest.fail("MediaInfo"))

    assert media_info_service.read_media_info_summary(str(iso))["audio_languages"] == "ESP / ENG"
    assert calls == [["bd_list_titles", "-l", str(iso)]]


def test_an_iso_named_bluray_still_goes_as_a_full_disc():
    from emuwarez_uploadrr.services.nomenclature import _infer_source_from_item
    from emuwarez_uploadrr.services.uploadrr_contract import tipo_de_subida
    iso = _infer_source_from_item({"path": "/movies/Dune.1080p.BluRay.iso", "source": "Full BluRay"})
    assert (iso, tipo_de_subida(iso)) == ("Full BluRay", "disc")
    assert _infer_source_from_item({"path": "/movies/Dune.1080p.BluRay.mkv"}) == "BluRay"


def test_the_enqueue_rules_of_another_tracker_read_an_iso_s_languages_too(isolated_db, monkeypatch):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.reglas_tracker import reglas_para_subir
    iso = {"item_type": "movie", "path": "/m/Peli.iso", "audio_languages": None, "subtitle_languages": None,
           "resolution": "1080p", "source": "Full BluRay"}
    read = {"audio_languages": "ESP / ENG", "subtitle_languages": None}
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda p: read)
    with connect(str(isolated_db / "e.db")) as conn:
        init_db(conn)
        assert reglas_para_subir(conn, iso, "nobs").permitido
        read = {"audio_languages": "ENG", "subtitle_languages": "ENG"}
        assert not reglas_para_subir(conn, iso, "nobs").permitido


def test_the_iso_languages_helper_maps_the_path_only_once(monkeypatch):
    from emuwarez_uploadrr.services import path_mapping
    monkeypatch.setattr(path_mapping, "resolve_local_path", lambda p, *a, **k: p.replace("/radarr/", "/media/"))
    seen = []
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda p: seen.append(p) or None)
    item = {"path": "/radarr/Peli.iso", "audio_languages": None}
    assert media_info_service.with_iso_languages(item) == item
    assert seen == ["/radarr/Peli.iso"]  # read_media_info_summary applies the mapping itself

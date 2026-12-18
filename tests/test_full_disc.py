"""A full Blu-ray ISO: the queue doesn't check it with MediaInfo like a loose file (disc_info reads its main title)."""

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


def test_an_iso_named_bluray_still_goes_as_a_full_disc():
    from emuwarez_uploadrr.services.nomenclature import _infer_source_from_item
    from emuwarez_uploadrr.services.uploadrr_contract import tipo_de_subida
    iso = _infer_source_from_item({"path": "/movies/Dune.1080p.BluRay.iso", "source": "Full BluRay"})
    assert (iso, tipo_de_subida(iso)) == ("Full BluRay", "disc")
    assert _infer_source_from_item({"path": "/movies/Dune.1080p.BluRay.mkv"}) == "BluRay"


def test_the_enqueue_rules_of_another_tracker_read_an_iso_s_languages_too(isolated_db, monkeypatch):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.tracker_rules import rules_for_upload
    iso = {"item_type": "movie", "path": "/m/Peli.iso", "audio_languages": None, "subtitle_languages": None,
           "resolution": "1080p", "source": "Full BluRay"}
    read = {"audio_languages": "ESP / ENG", "subtitle_languages": None}
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda p: read)
    with connect(str(isolated_db / "e.db")) as conn:
        init_db(conn)
        assert rules_for_upload(conn, iso, "nobs").permitido
        read = {"audio_languages": "ENG", "subtitle_languages": "ENG"}
        assert not rules_for_upload(conn, iso, "nobs").permitido


def test_the_iso_languages_helper_maps_the_path_only_once(monkeypatch):
    from emuwarez_uploadrr.services import path_mapping
    monkeypatch.setattr(path_mapping, "resolve_local_path", lambda p, *a, **k: p.replace("/radarr/", "/media/"))
    seen = []
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda p: seen.append(p) or None)
    item = {"path": "/radarr/Peli.iso", "audio_languages": None}
    assert media_info_service.with_file_languages(item) == item
    assert seen == ["/radarr/Peli.iso"]  # read_media_info_summary applies the mapping itself

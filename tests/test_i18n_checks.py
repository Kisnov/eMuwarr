"""The pre-upload checks, the preflight and the tracker rules in English (emuwarez_uploadrr/i18n)."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.i18n import set_language
from emuwarez_uploadrr.services import upload_checks as uc


@pytest.fixture(autouse=True)
def _english(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    set_language("en")
    yield
    set_language("es")


@pytest.fixture
def db_conn(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    return conn


def _movie(conn, path: str) -> int:
    conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status,
            path, size_bytes, audio_languages, source, updated_at)
           VALUES ('movie', 'X', 'Disponible', 'Sin petición', 'N/A', ?, 100, 'spa', 'WEB-DL', CURRENT_TIMESTAMP)""",
        (path,))
    conn.commit()
    return conn.execute("SELECT id FROM library_items ORDER BY id DESC LIMIT 1").fetchone()["id"]


def test_an_unreadable_file_fails_in_english(db_conn, tmp_path):
    check = uc.run_upload_checks(db_conn, _movie(db_conn, str(tmp_path / "gone.mkv")))["checks"][0]
    assert (check["id"], check["label"]) == ("accesible", "The file is not accessible")


def test_a_rejected_emuwarez_key_offers_its_fix_whatever_the_language(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services.settings import set_setting
    (tmp_path / "tmp").mkdir()
    set_setting(db_conn, "uploadrr.path", str(tmp_path))
    import emuwarez_uploadrr.services.image_hosts as ih
    import emuwarez_uploadrr.services.integration_tests as it
    monkeypatch.setattr(ih, "test_image_host", lambda hid, key=None, **k: {"ok": True})
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    iid = _movie(db_conn, str(f))

    for status, fix in (("invalid_key", "api_key"), ("not_configured", "api_key"), ("timeout", None)):
        monkeypatch.setattr(it, "test_emuwarez_connection", lambda status=status, **k: {
            "ok": False, "status": status, "message": "whatever the language"})
        emu = {c["id"]: c for c in uc.run_upload_checks(db_conn, iid)["checks"]}["emuwarez"]
        assert (emu["label"], emu["status"], emu.get("fix")) == ("eMuwarez unavailable", "fail", fix)


def test_the_format_reasons_in_english():
    from emuwarez_uploadrr.services.uploadrr_contract import motivo_formato_no_subible
    assert motivo_formato_no_subible("/data/film.avi") == (
        "It is a AVI: Uploadrr only uploads MKV, MP4 and TS. Convert it to MKV before uploading it.")
    assert motivo_formato_no_subible("/data/film.iso") is None
    assert motivo_formato_no_subible("/data/film.iso", in_pack=True) == (
        "It is an ISO: a disc image is uploaded on its own, not inside a pack.")


def test_the_tracker_rules_in_english():
    from emuwarez_uploadrr.services.reglas_tracker import copia_no_subible, motivo_audio_sin_idioma, reglas_de
    emu = reglas_de("emu", {"audio_languages": "eng/fre", "subtitle_languages": "eng"})
    assert (emu.permitido, emu.motivo) == (
        False, "Neither the audio (eng, fre) nor the subtitles (eng) are in Castilian Spanish.")
    assert reglas_de("emu", {"audio_languages": "spa"}).motivo == (
        "Castilian Spanish audio. Castilian Spanish subtitles are not required.")
    assert motivo_audio_sin_idioma([2]) == (
        "Audio track 2 has no language (und): the data is missing, set it in the upload wizard (“View tracks”; for a "
        "pack, next to the Audio field), or “No dialogue (zxx)” if it really has no dialogue.")
    assert copia_no_subible("HDCAM-1080p", "/data/Film (2024).mkv")[0] == (
        "Radarr/Sonarr have it as a cinema recording (CAM) (“HDCAM”): no tracker accepts that type of copy.")
    assert copia_no_subible("WEBDL-1080p", "/data/Film.2024.1080p.UPSCALED.mkv")[1] == (
        "The file name says “UPSCALED”: if it is an upscale, no tracker accepts upscales.")


def test_the_preflight_in_english():
    from emuwarez_uploadrr.services.upload_preflight import validate_upload_preconditions
    result = validate_upload_preconditions({"id": 1, "local_status": "Faltante", "instance_type": "radarr"})
    assert "The item is not available locally." in result["errors"]
    assert "The item has no file path recorded." in result["errors"]
    assert "There is no TMDb ID. It is recommended for the upload." in result["warnings"]


def test_the_uploads_folder_link_kind_does_not_depend_on_the_language(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    r = uc.run_upload_checks(db_conn, _movie(db_conn, str(f)), scope="content")
    check = next(c for c in r["checks"] if c["id"] == "carpeta_subida")
    assert (check["status"], check["link"]) == ("ok", "hard")
    assert check["message"].endswith("(hard link)")

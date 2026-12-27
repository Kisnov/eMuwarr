"""A full DVD kept as a VIDEO_TS folder: one film, named FDVD from its main title set, uploaded as the whole disc."""
import json
import os
import shutil
import struct
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from emuwarr.services.settings import set_setting_canonical
from emuwarr.services import disc_info, full_disc, media_info_service, upload_folder


pytestmark = pytest.mark.usefixtures("no_english_title")


def ifo(audio=("es", "en"), subtitles=("es",)) -> bytes:
    """The start of a VTS IFO (VTS_MAT): its id, then the audio and subpicture attributes, each with a language."""
    data = bytearray(0x400)
    data[0:12] = b"DVDVIDEO-VTS"
    struct.pack_into(">H", data, 0x202, len(audio))
    for n, code in enumerate(audio):
        data[0x204 + n * 8] = 0b000_0_01_00 if code else 0  # AC-3, language type 1 when there is one
        data[0x204 + n * 8 + 2:0x204 + n * 8 + 4] = (code or "\0\0").encode()
    struct.pack_into(">H", data, 0x254, len(subtitles))
    for n, code in enumerate(subtitles):
        data[0x256 + n * 6] = 1
        data[0x256 + n * 6 + 2:0x256 + n * 6 + 4] = code.encode()
    return bytes(data)


def _dvd(root: Path, sets=(("01", (2_000, 1_000)), ("02", (500,)))) -> Path:
    """A DVD folder: VIDEO_TS with a menu and the title sets' VOBs (bytes of the given sizes), and an empty AUDIO_TS
    (a torrent holds no empty folder, so it never goes up).
    Returns the main VOB."""
    folder = root / "VIDEO_TS"
    folder.mkdir(parents=True)
    (root / "AUDIO_TS").mkdir()
    (folder / "VIDEO_TS.IFO").write_bytes(b"DVDVIDEO-VMG")
    (folder / "VIDEO_TS.VOB").write_bytes(b"m" * 5_000)  # the menu: never the film, however big
    for title_set, sizes in sets:
        (folder / f"VTS_{title_set}_0.IFO").write_bytes(ifo())
        for part, size in enumerate(sizes, 1):
            (folder / f"VTS_{title_set}_{part}.VOB").write_bytes(b"v" * size)
    (root / "movie.nfo").write_text("<movie/>")
    return folder / "VTS_01_1.VOB"


@pytest.fixture(autouse=True)
def _empty_cache():
    disc_info._CACHE.clear()
    yield
    disc_info._CACHE.clear()


@pytest.mark.parametrize("path, root", [
    ("/m/Amelie (2001)/VIDEO_TS/VTS_01_1.VOB", "/m/Amelie (2001)"),
    # Uploadrr finds a DVD's VOBs and IFOs by their names in capitals, as on every DVD: a lower-case copy isn't one.
    ("/m/Amelie (2001)/VIDEO_TS/vts_01_1.vob", None),
    ("/m/Amelie (2001)/VIDEO_TS/VTS_01_1.vob", None),
    ("/m/Amelie (2001)/video_ts/VTS_01_1.VOB", None),  # the folder's name is exact on every DVD
    ("/m/Amelie (2001)/VIDEO_TS/VTS_01_0.IFO", None),
    ("/m/Amelie (2001)/VTS_01_1.VOB", None),
    ("", None),
    (None, None),
])
def test_the_disc_root_is_the_folder_that_holds_video_ts(path, root):
    assert full_disc.dvd_root(path) == root
    assert full_disc.disc_folder_root(path) == root
    assert full_disc.is_full_disc(path) is (root is not None)


def test_a_dvd_is_fdvd_and_a_blu_ray_full_bluray(tmp_path):
    assert full_disc.disc_source("/m/Amelie/VIDEO_TS/VTS_01_1.VOB") == "FDVD"
    assert full_disc.disc_source("/m/Dune/BDMV/STREAM/00800.m2ts") == "Full BluRay"
    assert full_disc.disc_source(str(tmp_path / "missing.iso")) == "Full BluRay"
    assert full_disc.disc_source("/m/Dune.mkv") is None
    from emuwarr.services.nomenclature import _infer_source_from_item
    assert _infer_source_from_item({"path": "/m/Amelie.2001.1080p.BluRay/VIDEO_TS/VTS_01_1.VOB"}) == "FDVD"


def test_a_dvd_weighs_its_whole_disc_and_stands_for_it_by_its_main_vob(tmp_path):
    vob = _dvd(tmp_path / "Amelie")
    assert full_disc.main_stream(str(tmp_path / "Amelie")) == str(vob)
    # VIDEO_TS: its IFO, the menu VOB, two IFOs and three VOBs; nothing of Radarr's.
    assert full_disc.disc_size(str(tmp_path / "Amelie")) == 12 + 5_000 + 2 * 0x400 + 2_000 + 1_000 + 500


def test_the_main_title_set_is_the_one_whose_vobs_weigh_most(tmp_path):
    _dvd(tmp_path / "A", sets=(("01", (400,)), ("02", (300, 300))))
    assert disc_info.main_title_set(tmp_path / "A" / "VIDEO_TS") == "02"
    _dvd(tmp_path / "B", sets=(("01", (300,)), ("02", (300,))))
    assert disc_info.main_title_set(tmp_path / "B" / "VIDEO_TS") == "01"  # a tie goes to the first


def test_the_ifo_gives_each_stream_its_language(tmp_path):
    path = tmp_path / "VTS_01_0.IFO"
    path.write_bytes(ifo(audio=("es", None, "en"), subtitles=("es", "en")))
    assert disc_info.ifo_languages(path) == {
        "audio": [{"pid": 0, "language": "es"}, {"pid": 1, "language": None}, {"pid": 2, "language": "en"}],
        "subtitles": [{"pid": 0, "language": "es"}, {"pid": 1, "language": "en"}]}
    path.write_bytes(b"DVDVIDEO-VMG" + bytes(0x400))
    with pytest.raises(ValueError):
        disc_info.ifo_languages(path)


@pytest.mark.parametrize("track, number", [
    ({"@type": "Audio", "ID": "189-128"}, 0),  # AC-3 0x80
    ({"@type": "Audio", "ID": "189-137"}, 1),  # DTS 0x89
    ({"@type": "Audio", "ID": "189-161"}, 1),  # LPCM 0xA1
    ({"@type": "Audio", "ID": "192"}, 0),      # MPEG audio 0xC0
    ({"@type": "Text", "ID": "189-33"}, 1),    # subpicture 0x21
    ({"@type": "Audio", "ID": ""}, None),
])
def test_a_vob_track_s_stream_number(track, number):
    assert disc_info._dvd_stream(track) == number


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("mediainfo")), reason="needs ffmpeg and mediainfo")
def test_a_dvd_is_named_from_its_main_title_set(tmp_path):
    vob = _dvd(tmp_path / "Amelie (2001)", sets=(("01", (1,)),))
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=720x576:rate=25", "-f", "lavfi",
                    "-i", "sine=sample_rate=48000", "-filter_complex",
                    "[1]aformat=channel_layouts=5.1,asplit=2[a][b];[b]pan=stereo|c0=c0|c1=c1[c]",
                    "-map", "0:v", "-map", "[a]", "-map", "[c]", "-t", "2", "-target", "pal-dvd", "-c:a", "ac3",
                    "-f", "vob", str(vob)], check=True, timeout=120)
    report = media_info_service.build_mediainfo_report(str(vob))
    assert report["available"] and report["resolution"] == "576p"
    assert {row["field"]: row["emu"] for row in report["rows"]}["Códec de vídeo"] == "MPEG"
    assert report["audio_summary"] == "ESP DD 5.1 ENG DD 2.0" and report["pistas_sin_idioma"] == []
    assert media_info_service.read_media_info_summary(str(vob))["audio_languages"] == "ESP / ENG"


def test_without_mediainfo_a_dvd_still_has_its_languages(monkeypatch, tmp_path):
    vob = _dvd(tmp_path / "Amelie")
    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: False)
    assert media_info_service.read_media_info_summary(str(vob)) == {
        "video_codec": None, "audio_codec": None, "audio_languages": "ESP / ENG", "subtitle_languages": "ESP"}


def _iso9660(path: Path, names: list[str]) -> None:
    """The smallest ISO 9660 image whose root directory lists `names` (folders)."""
    def record(name: bytes, extent: int) -> bytes:
        length = 33 + len(name) + (len(name) + 1) % 2
        data = bytearray(length)
        data[0] = length
        data[2:6], data[10:14] = extent.to_bytes(4, "little"), (2048).to_bytes(4, "little")
        data[25], data[32] = 2, len(name)
        data[33:33 + len(name)] = name
        return bytes(data)

    volume = bytearray(2048)
    volume[0], volume[1:6], volume[6] = 1, b"CD001", 1
    volume[156:190] = record(b"\0", 18)
    root = b"".join([record(b"\0", 18), record(b"\1", 18)] + [record(n.encode(), 19) for n in names])
    path.write_bytes(bytes(16 * 2048) + bytes(volume) + bytes(2048) + root.ljust(2048, b"\0"))


def test_a_dvd_image_is_told_from_a_blu_ray_one(tmp_path):
    dvd, other, blu_ray = tmp_path / "Amelie.iso", tmp_path / "Data.iso", tmp_path / "Dune.iso"
    _iso9660(dvd, ["AUDIO_TS", "VIDEO_TS"])
    _iso9660(other, ["BDMV"])
    blu_ray.write_bytes(bytes(40 * 2048))  # UDF only: no ISO 9660 volume
    assert [full_disc.is_dvd_image(str(p)) for p in (dvd, other, blu_ray, tmp_path / "missing.iso")] == [
        True, False, False, False]
    assert full_disc.disc_source(str(dvd)) == "FDVD"
    from emuwarr.services.uploadrr_contract import motivo_formato_no_subible
    assert motivo_formato_no_subible(str(dvd)).startswith("Es un DVD en ISO")
    assert motivo_formato_no_subible(str(blu_ray)) is None


def test_a_blu_ray_image_with_an_iso_9660_bridge_is_held_back(tmp_path):
    # go-bdinfo stops at an ISO 9660 descriptor before the UDF ones (genisoimage -udf writes one), so Uploadrr's BDInfo
    # step would fail after the screenshots: the app says so before the upload instead.
    from emuwarr.services.uploadrr_contract import motivo_formato_no_subible
    bridged, pure = tmp_path / "Dune.iso", tmp_path / "Arrival.iso"
    _iso9660(bridged, ["BDMV", "CERTIFICATE"])
    pure.write_bytes(bytes(16 * 2048) + b"\0BEA01\1".ljust(2048, b"\0") + b"\0NSR02\1".ljust(2048, b"\0"))
    assert [full_disc.has_iso9660_volume(str(p)) for p in (bridged, pure, tmp_path / "missing.iso")] == [
        True, False, False]
    assert motivo_formato_no_subible(str(bridged)).startswith("Este ISO de Blu-ray lleva también un sistema de "
                                                              "archivos ISO 9660")
    assert motivo_formato_no_subible(str(pure)) is None
    assert motivo_formato_no_subible(str(bridged), in_pack=True).startswith("Es un ISO: una imagen de disco se sube")


def test_a_cut_iso_directory_is_not_taken_for_a_dvd(tmp_path):
    image = tmp_path / "Cut.iso"
    _iso9660(image, ["VIDEO_TS"])
    data = bytearray(image.read_bytes())
    root = 18 * 2048
    data[root + 34 + 34:] = b"\x40"  # a third record that says 64 bytes, with the directory over after one
    image.write_bytes(bytes(data))
    assert full_disc.is_dvd_image(str(image)) is False


def test_a_name_longer_than_its_record_is_not_read_into_the_next(tmp_path):
    image = tmp_path / "Data.iso"
    _iso9660(image, ["AUDIO", "VIDEO_TS"])
    data = bytearray(image.read_bytes())
    data[18 * 2048 + 34 + 34 + 32] = 50  # «AUDIO» claims 50 bytes, which would run into the «VIDEO_TS» record
    image.write_bytes(bytes(data))
    assert full_disc.is_dvd_image(str(image)) is False


def test_a_dvd_with_a_lower_case_ifo_is_held_back(tmp_path):
    from emuwarr.services.uploadrr_contract import motivo_formato_no_subible
    vob = _dvd(tmp_path / "Amelie")
    assert motivo_formato_no_subible(str(vob)) is None
    (vob.parent / "VTS_01_0.IFO").rename(vob.parent / "vts_01_0.ifo")
    assert motivo_formato_no_subible(str(vob)).startswith("Este DVD tiene ficheros con el nombre en minúsculas "
                                                          "(vts_01_0.ifo)")


def test_lower_case_vobs_are_not_a_disc(tmp_path):
    folder = tmp_path / "Amelie" / "VIDEO_TS"
    folder.mkdir(parents=True)
    (folder / "vts_01_1.vob").write_bytes(b"v" * 100)
    assert full_disc.main_stream(str(tmp_path / "Amelie")) is None


@pytest.mark.parametrize("inner", ["VIDEO_TS", "AUDIO_TS"])
def test_a_manual_folder_set_to_the_disc_s_own_folder(tmp_path, monkeypatch, inner):
    from emuwarr.services.library import carpeta
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    vob = _dvd(tmp_path / "Amelie")
    found = carpeta._videos(str(tmp_path / "Amelie" / inner))
    # VIDEO_TS is the one disc; any other folder is walked as always (AUDIO_TS holds nothing).
    assert found == ([str(vob)] if inner == "VIDEO_TS" else [])
    assert carpeta._videos(str(tmp_path)) == [str(vob)]
    # Named after the disc's own folder, as when the manual folder is the disc root: never «..».
    assert carpeta._relative_path(str(vob), str(tmp_path / "Amelie" / "VIDEO_TS")) == "."
    assert carpeta._relative_path(str(vob), str(tmp_path / "Amelie")) == "."
    assert carpeta._relative_path(str(vob), str(tmp_path)) == "Amelie"


def test_a_dvd_uploads_alone_but_never_in_a_pack():
    from emuwarr.services.tracker_rules import non_mkv_notice
    from emuwarr.services.uploadrr_contract import motivo_formato_no_subible
    vob = "/m/Amelie/VIDEO_TS/VTS_01_1.VOB"
    assert motivo_formato_no_subible(vob) is None
    assert motivo_formato_no_subible(vob, in_pack=True).startswith("Es un DVD completo (carpeta VIDEO_TS)")
    assert motivo_formato_no_subible("/m/Amelie/VTS_01_1.VOB").startswith("Es un VOB")
    assert non_mkv_notice(vob).startswith("Es un DVD completo:")


def test_radarr_calls_a_dvd_folder_fdvd():
    from emuwarr.integrations import radarr
    movie = {"id": 1, "title": "Amelie", "year": 2001, "hasFile": True, "tmdbId": 194,
             "movieFile": {"path": "/movies/Amelie (2001)/VIDEO_TS/VTS_01_1.VOB", "size": 1000,
                           "quality": {"quality": {"name": "DVD-R"}}}}
    assert radarr.movie_to_library_item(movie, instance_id=1, instance_name="Radarr").source == "FDVD"


def test_the_manual_folder_counts_a_dvd_as_one_film(isolated_db, tmp_path, monkeypatch):
    from emuwarr.database import connect, init_db
    from emuwarr.models import InstanceConfig
    from emuwarr.services.library import carpeta
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda p: None)
    library = tmp_path / "lib"
    vob = _dvd(library / "Amelie.2001.DVD9")
    conn = connect(isolated_db / "e.db")
    init_db(conn)
    set_setting_canonical(conn, "library.additional_roots", json.dumps([str(tmp_path)]))
    cur = conn.execute("INSERT INTO instances (name, type, url, api_key, enabled) VALUES ('Discos', 'carpeta', ?, '', 1)",
                       (str(library),))
    conn.commit()
    instance = InstanceConfig(id=cur.lastrowid, name="Discos", type="carpeta", url=str(library), api_key="")
    assert carpeta.escanear(conn, instance, visto="2026-12-10T00:00:00", tiene_filas=False) == (1, 0)
    row = dict(conn.execute("SELECT title, year, source, path, external_id, size_bytes FROM library_items").fetchone())
    conn.close()
    assert row == {"title": "Amelie", "year": 2001, "source": "FDVD", "path": str(vob),
                   "external_id": "peli:Amelie.2001.DVD9",
                   "size_bytes": full_disc.disc_size(str(library / "Amelie.2001.DVD9"))}


def test_a_manual_folder_set_to_video_ts_names_the_film_after_the_disc(isolated_db, tmp_path, monkeypatch):
    from emuwarr.database import connect, init_db
    from emuwarr.models import InstanceConfig
    from emuwarr.services.library import carpeta
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda p: None)
    vob = _dvd(tmp_path / "Amelie.2001")
    root = str(vob.parent)  # the disc's own VIDEO_TS
    conn = connect(isolated_db / "e.db")
    init_db(conn)
    set_setting_canonical(conn, "library.additional_roots", json.dumps([str(tmp_path)]))
    cur = conn.execute("INSERT INTO instances (name, type, url, api_key, enabled) VALUES ('Disco', 'carpeta', ?, '', 1)",
                       (root,))
    conn.commit()
    instance = InstanceConfig(id=cur.lastrowid, name="Disco", type="carpeta", url=root, api_key="")
    assert carpeta.escanear(conn, instance, visto="2026-12-11T00:00:00", tiene_filas=False) == (1, 0)
    row = dict(conn.execute("SELECT title, year, source, path FROM library_items").fetchone())
    conn.close()
    assert row == {"title": "Amelie", "year": 2001, "source": "FDVD", "path": str(vob)}


def test_the_dvd_tree_is_linked_under_the_release_name(tmp_path):
    _dvd(tmp_path / "Amelie")
    uploads = tmp_path / "uploads"
    result = upload_folder.prepare_disc_folder("Amelie.2001.576p.FDVD", str(tmp_path / "Amelie"), root=str(uploads))
    assert result["status"] == "ready", result
    target = uploads / "Amelie.2001.576p.FDVD"
    assert sorted(str(p.relative_to(target)) for p in target.rglob("*")) == [
        "VIDEO_TS", "VIDEO_TS/VIDEO_TS.IFO", "VIDEO_TS/VIDEO_TS.VOB", "VIDEO_TS/VTS_01_0.IFO",
        "VIDEO_TS/VTS_01_1.VOB", "VIDEO_TS/VTS_01_2.VOB", "VIDEO_TS/VTS_02_0.IFO", "VIDEO_TS/VTS_02_1.VOB"]
    assert os.path.samefile(target / "VIDEO_TS" / "VTS_01_1.VOB", tmp_path / "Amelie" / "VIDEO_TS" / "VTS_01_1.VOB")


@pytest.mark.usefixtures("ficheros_de_mentira")
def test_the_queue_hands_uploadrr_the_dvd_folder(isolated_db, tmp_path, monkeypatch):
    from emuwarr.database import connect, init_db
    from emuwarr.services import upload_queue as uq, uploadrr_contract
    from emuwarr.services.settings import set_setting
    from emuwarr.services.upload_execution import _upload_concurrency_gate, validate_upload_job_start

    db_conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(db_conn)
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(tmp_path)])
    vob = _dvd(tmp_path / "lib" / "Amelie (2001)")
    db_conn.execute(
        "INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, path, "
        "size_bytes, audio_languages, tmdb_id, updated_at) VALUES ('movie', 'Amelie', 'Disponible', 'Sin petición', "
        "'N/A', ?, 100, 'spa', '1', CURRENT_TIMESTAMP)", (str(vob),))
    job_id = db_conn.execute(
        "INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path, created_at, updated_at) "
        "VALUES (1, 'queued', 'queued', 'Amelie', ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (str(vob), str(vob))).lastrowid
    (tmp_path / "U").mkdir()
    (tmp_path / "U" / "upload.py").write_text("")
    for k, v in (("emu.api_key", "a"), ("tmdb.api_key", "b"), ("uploadrr.path", str(tmp_path / "U"))):
        set_setting(db_conn, k, v)
    db_conn.commit()
    plan = {"status": "ready", "source_path": str(vob), "nombre": "Amelie.2001.576p.FDVD",
            "proposal": {"year": 2001, "resolution": "576p", "source": "FDVD"}}
    seen = {}

    def start(job_id, **_kw):
        seen.update(dict(db_conn.execute("SELECT prepared_path, status FROM upload_jobs WHERE id = ?",
                                         (job_id,)).fetchone()))
        seen["errors"] = validate_upload_job_start(job_id, conn=db_conn)["errors"]
        return {"error": None}

    with patch("emuwarr.services.upload_execution.start_upload_job", start), \
         patch("emuwarr.services.nomenclature.build_nomenclature_apply_plan", lambda *a, **k: plan):
        uq._run_queued_job(job_id)
    _upload_concurrency_gate.release()  # the queue hands its slot to Uploadrr's thread, which doesn't exist here
    failure = db_conn.execute("SELECT error_message FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()[0]
    db_conn.close()
    target = tmp_path / "uploads" / "EMU" / "Amelie.2001.576p.DVD"
    assert seen.get("status") == "ready", failure
    assert seen["prepared_path"] == str(target) and seen["errors"] == []
    assert os.path.samefile(target / "VIDEO_TS" / "VTS_01_1.VOB", vob)

"""A full Blu-ray kept as a BDMV folder: Radarr's path is one of its streams, and what goes up is the disc's tree."""
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from emuwarez_uploadrr.services import full_disc, media_info_service, upload_folder


pytestmark = pytest.mark.usefixtures("no_english_title")


# What _disc's BDMV and CERTIFICATE trees weigh: index.bdmv, 00800.mpls, id.bdmv and the two streams, without
# the .DS_Store or Radarr's .nfo and poster.
DISC_SIZE = 4 + 4 + 4 + 300 + 10


def _disc(root: Path, streams=(("00800.m2ts", 300), ("00001.m2ts", 10))) -> Path:
    """A disc folder as Radarr leaves it: BDMV and CERTIFICATE, plus Radarr's own files in the root."""
    (root / "BDMV" / "STREAM").mkdir(parents=True)
    (root / "BDMV" / "PLAYLIST").mkdir()
    (root / "CERTIFICATE").mkdir()
    (root / "BDMV" / "index.bdmv").write_bytes(b"INDX")
    (root / "BDMV" / ".DS_Store").write_bytes(b"mac")  # never in the torrent
    (root / "BDMV" / "PLAYLIST" / "00800.mpls").write_bytes(b"MPLS")
    (root / "CERTIFICATE" / "id.bdmv").write_bytes(b"BDID")
    for name, size in streams:
        (root / "BDMV" / "STREAM" / name).write_bytes(b"x" * size)
    (root / "movie.nfo").write_text("<movie/>")
    (root / "poster.jpg").write_bytes(b"jpg")
    return root / "BDMV" / "STREAM" / streams[0][0]


@pytest.mark.parametrize("path, root", [
    ("/m/Dune (2021)/BDMV/STREAM/00800.m2ts", "/m/Dune (2021)"),
    ("/BDMV/STREAM/00800.m2ts", "/"),
    # Only a stream right in BDMV/STREAM, with those exact names (Uploadrr looks for them so).
    ("/m/Dune (2021)/bdmv/stream/00800.m2ts", None),
    ("/m/Dune (2021)/BDMV/index.bdmv", None),
    ("/m/Dune (2021)/BDMV/STREAM/00800.mkv", None),
    ("/m/Dune (2021)/Dune.mkv", None),
    # A library folder that is merely called BDMV holds files, not a disc.
    ("/data/media/BDMV/Movie (2020)/Movie.2020.1080p.BluRay.mkv", None),
    ("/data/media/BDMV/Movie (2020)/BDMV/STREAM/00800.m2ts", "/data/media/BDMV/Movie (2020)"),
    ("/m/BDMV", None),  # a file named BDMV is not a disc
    ("", None),
    (None, None),
])
def test_the_disc_root_is_the_folder_that_holds_bdmv_stream(path, root):
    assert full_disc.bdmv_root(path) == root
    assert full_disc.is_full_disc(path) is (root is not None)


def test_an_iso_is_a_full_disc_too():
    assert full_disc.is_full_disc("/m/Dune.ISO") and full_disc.bdmv_root("/m/Dune.iso") is None


def test_the_disc_files_are_its_bdmv_and_certificate_trees(tmp_path):
    _disc(tmp_path)
    assert sorted(rel for _p, rel in full_disc.disc_files(str(tmp_path))) == [
        "BDMV/PLAYLIST/00800.mpls", "BDMV/STREAM/00001.m2ts", "BDMV/STREAM/00800.m2ts", "BDMV/index.bdmv",
        "CERTIFICATE/id.bdmv"]


def test_a_disc_folder_weighs_its_whole_disc(tmp_path):
    _disc(tmp_path / "Dune")
    assert full_disc.disc_size(str(tmp_path / "Dune")) == DISC_SIZE
    assert full_disc.disc_size(str(tmp_path / "missing")) is None


def test_radarr_s_stream_of_a_disc_weighs_the_whole_disc(isolated_db, tmp_path):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.models import LibraryItem
    from emuwarez_uploadrr.services.library.sync import _with_disc_size
    stream = _disc(tmp_path / "Dune")
    item = LibraryItem(id=None, item_type="movie", title="Dune", path=str(stream), size_bytes=300)
    # A disc this app can't reach keeps Radarr's size; a loose file is never touched.
    unreachable = LibraryItem(id=None, item_type="movie", title="X", path="/nowhere/X/BDMV/STREAM/00800.m2ts",
                              size_bytes=300)
    mkv = LibraryItem(id=None, item_type="movie", title="Y", path=str(tmp_path / "Y.mkv"), size_bytes=5)
    with connect(str(isolated_db / "e.db")) as conn:
        init_db(conn)
        for each in (item, unreachable, mkv):
            _with_disc_size(conn, each)
    assert (item.size_bytes, unreachable.size_bytes, mkv.size_bytes) == (DISC_SIZE, 300, 5)


def test_the_main_stream_is_the_largest(tmp_path):
    _disc(tmp_path, streams=(("00002.m2ts", 50), ("00800.m2ts", 300), ("00900.m2ts", 300)))
    assert full_disc.main_stream(str(tmp_path)) == str(tmp_path / "BDMV" / "STREAM" / "00800.m2ts")
    assert full_disc.main_stream(str(tmp_path / "nothing")) is None


def test_a_stream_of_a_disc_uploads_but_a_loose_m2ts_does_not():
    from emuwarez_uploadrr.services.uploadrr_contract import motivo_formato_no_subible
    stream = "/m/Dune (2021)/BDMV/STREAM/00800.m2ts"
    assert motivo_formato_no_subible(stream) is None
    assert motivo_formato_no_subible(stream, in_pack=True) == (
        "Es un Blu-ray completo (carpeta BDMV): un disco se sube solo, no dentro de un pack.")
    assert "Uploadrr solo sube MKV, MP4 y TS" in motivo_formato_no_subible("/m/Dune/00800.m2ts")


def test_a_disc_folder_is_a_full_bluray_whatever_its_name_says():
    from emuwarez_uploadrr.services.nomenclature import _infer_source_from_item
    from emuwarez_uploadrr.services.uploadrr_contract import tipo_de_subida
    source = _infer_source_from_item({"path": "/m/Dune.2021.1080p.BluRay/BDMV/STREAM/00800.m2ts"})
    assert (source, tipo_de_subida(source)) == ("Full BluRay", "disc")


@pytest.mark.parametrize("quality", ["BR-DISK", "Bluray-1080p"])
def test_a_radarr_bdmv_stream_is_full_bluray(quality):
    from emuwarez_uploadrr.integrations import radarr
    movie = {"id": 1, "title": "Dune", "year": 2021, "tmdbId": 438631,
             "movieFile": {"id": 10, "path": "/movies/Dune (2021)/BDMV/STREAM/00800.m2ts",
                           "quality": {"quality": {"name": quality}}}}
    assert radarr.movie_to_library_item(movie, instance_id=1, instance_name="Radarr").source == "Full BluRay"


def test_a_disc_s_language_notice_is_about_the_disc():
    from emuwarez_uploadrr.services.tracker_rules import non_mkv_notice
    assert non_mkv_notice("/m/Dune/BDMV/STREAM/00800.m2ts").startswith("Es un Blu-ray completo:")


# ---------------------------------------------------------------------------
# The uploads folder
# ---------------------------------------------------------------------------

def test_the_disc_tree_is_hard_linked_under_the_release_name(tmp_path):
    _disc(tmp_path / "Dune (2021)")
    uploads = tmp_path / "uploads"
    result = upload_folder.prepare_disc_folder("Dune.2021.1080p.Full.BluRay", str(tmp_path / "Dune (2021)"),
                                               root=str(uploads))
    target = uploads / "Dune.2021.1080p.Full.BluRay"
    assert result["status"] == "ready" and result["carpeta"] == str(target) and result["cuantos"] == 5
    assert sorted(str(p.relative_to(target)) for p in target.rglob("*") if p.is_file()) == [
        "BDMV/PLAYLIST/00800.mpls", "BDMV/STREAM/00001.m2ts", "BDMV/STREAM/00800.m2ts", "BDMV/index.bdmv",
        "CERTIFICATE/id.bdmv"]  # Radarr's .nfo and poster stay out
    stream = target / "BDMV" / "STREAM" / "00800.m2ts"
    assert os.path.samefile(stream, tmp_path / "Dune (2021)" / "BDMV" / "STREAM" / "00800.m2ts")


def test_a_retry_redoes_the_disc_folder(tmp_path):
    _disc(tmp_path / "Dune")
    uploads = tmp_path / "uploads"
    stale = uploads / "Dune.Full.BluRay" / "BDMV" / "STREAM" / "99999.m2ts"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"old")
    assert upload_folder.prepare_disc_folder("Dune.Full.BluRay", str(tmp_path / "Dune"),
                                             root=str(uploads))["status"] == "ready"
    assert not stale.exists() and (stale.parent / "00800.m2ts").exists()


@pytest.mark.parametrize("name", ["", "..", "a/b"])
def test_a_disc_name_that_is_not_a_folder_name_is_refused(tmp_path, name):
    _disc(tmp_path / "Dune")
    result = upload_folder.prepare_disc_folder(name, str(tmp_path / "Dune"), root=str(tmp_path / "uploads"))
    assert result["status"] == "blocked" and not (tmp_path / "uploads").exists()


def test_a_folder_without_a_disc_is_refused(tmp_path):
    (tmp_path / "Dune").mkdir()
    result = upload_folder.prepare_disc_folder("Dune", str(tmp_path / "Dune"), root=str(tmp_path / "uploads"))
    assert result["status"] == "blocked" and "BDMV" in result["errors"][0]


def test_a_failed_link_leaves_no_half_disc(tmp_path):
    _disc(tmp_path / "Dune")

    def fails(source, target):
        if source.endswith("00800.m2ts"):
            raise OSError(5, "I/O error")
        return upload_folder.plain_link(source, target)

    result = upload_folder.prepare_disc_folder("Dune", str(tmp_path / "Dune"), root=str(tmp_path / "uploads"),
                                               link=fails)
    assert result["status"] == "blocked" and not (tmp_path / "uploads" / "Dune").exists()


# ---------------------------------------------------------------------------
# Names and languages
# ---------------------------------------------------------------------------

def test_the_nomenclature_names_a_disc_folder_without_an_extension_and_never_renames_it(isolated_db, tmp_path):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.nomenclature import build_nomenclature_apply_plan
    stream = _disc(tmp_path / "Dune (2021)")
    conn = connect(isolated_db / "e.db")
    init_db(conn)
    conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, "
                 "path, tmdb_id, year) VALUES ('movie', 'Dune', 'Disponible', 'none', 'Pendiente', ?, '1', 2021)",
                 (str(stream),))
    conn.commit()
    with patch.object(upload_folder, "UPLOADS_ROOT", str(tmp_path)), \
         patch.object(media_info_service, "read_media_info_summary", return_value=None):
        plan = build_nomenclature_apply_plan(1, conn=conn)
    conn.close()
    assert plan["status"] == "ready", plan
    assert not plan["nombre"].endswith(".m2ts") and "Full.BluRay" in plan["nombre"]
    # The disc is inside tmp_path, which is the uploads folder here: still never renamed in place.
    assert plan["renombrable"] is False and plan["destination_path"] is None


def test_the_disc_s_main_title_languages_win_over_radarr_s_for_a_bdmv_item(monkeypatch):
    read = []
    monkeypatch.setattr(media_info_service, "read_media_info_summary",
                        lambda p: read.append(p) or {"audio_languages": "ESP / ENG", "subtitle_languages": None})
    item = {"path": "/m/Dune/BDMV/STREAM/00800.m2ts", "audio_languages": "ENG"}
    assert media_info_service.with_file_languages(item)["audio_languages"] == "ESP / ENG"
    assert read == ["/m/Dune/BDMV/STREAM/00800.m2ts"]
    # A plain file's own read wins too (test_latino_es419.py).
    mkv = {"path": "/m/Dune.mkv", "audio_languages": None}
    assert media_info_service.with_file_languages(mkv)["audio_languages"] == "ESP / ENG"
    # Without the disc's answer, the library's languages stay.
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda p: None)
    assert media_info_service.with_file_languages(item) == item
    # A read disc with no subtitles drops the ones the library had from a single stream or VOB.
    monkeypatch.setattr(media_info_service, "read_media_info_summary",
                        lambda p: {"audio_languages": "ENG", "subtitle_languages": None})
    vob = {"path": "/m/Amelie/VIDEO_TS/VTS_01_1.VOB", "audio_languages": "ENG", "subtitle_languages": "ESP"}
    assert media_info_service.with_file_languages(vob)["subtitle_languages"] is None


def test_a_disc_is_never_prepared_on_top_of_itself(tmp_path):
    uploads = tmp_path / "uploads"
    stream = _disc(uploads / "Dune")
    result = upload_folder.prepare_disc_folder("Dune", str(uploads / "Dune"), root=str(uploads))
    assert result["status"] == "blocked" and "ya está en" in result["errors"][0]
    assert stream.exists()


def test_a_symlinked_file_in_a_disc_blocks_it(tmp_path):
    _disc(tmp_path / "Dune")
    (tmp_path / "secret.txt").write_text("not the disc")
    os.symlink(tmp_path / "secret.txt", tmp_path / "Dune" / "BDMV" / "STREAM" / "00002.m2ts")
    with pytest.raises(OSError):
        full_disc.disc_files(str(tmp_path / "Dune"))
    # Neither left out (an incomplete disc) nor linked: the upload stops.
    result = upload_folder.prepare_disc_folder("Dune", str(tmp_path / "Dune"), root=str(tmp_path / "uploads"))
    assert result["status"] == "blocked" and "00002.m2ts" in result["errors"][0]
    assert not (tmp_path / "uploads" / "Dune").exists()


def test_an_unreadable_disc_folder_is_not_half_prepared(tmp_path, monkeypatch):
    _disc(tmp_path / "Dune")

    def walk(top, onerror=None, **_kwargs):
        onerror(OSError(13, "Permission denied", top))
        return iter(())

    monkeypatch.setattr(full_disc.os, "walk", walk)
    result = upload_folder.prepare_disc_folder("Dune.Full", str(tmp_path / "Dune"), root=str(tmp_path / "uploads"))
    assert result["status"] == "blocked" and "No se pudo leer el disco" in result["errors"][0]


# ---------------------------------------------------------------------------
# The manual folder
# ---------------------------------------------------------------------------

def test_the_manual_folder_counts_a_disc_as_one_film(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services.library import carpeta
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    _disc(tmp_path / "Dune (2021)")
    (tmp_path / "Arrival (2016).mkv").write_bytes(b"x")
    assert carpeta._videos(str(tmp_path)) == [
        str(tmp_path / "Arrival (2016).mkv"), str(tmp_path / "Dune (2021)" / "BDMV" / "STREAM" / "00800.m2ts")]
    stream = str(tmp_path / "Dune (2021)" / "BDMV" / "STREAM" / "00800.m2ts")
    assert carpeta._relative_path(stream, str(tmp_path)) == "Dune (2021)"
    # The folder itself can be the disc.
    assert carpeta._videos(str(tmp_path / "Dune (2021)")) == [stream]
    assert carpeta._relative_path(stream, str(tmp_path / "Dune (2021)")) == "."


def test_the_manual_folder_walks_a_folder_merely_called_bdmv(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services.library import carpeta
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    film = tmp_path / "BDMV" / "Movie (2020)" / "Movie.2020.1080p.BluRay.mkv"
    film.parent.mkdir(parents=True)
    film.write_bytes(b"x")
    assert carpeta._videos(str(tmp_path)) == [str(film)]
    assert carpeta._relative_path(str(film), str(tmp_path)) == os.path.join("BDMV", "Movie (2020)",
                                                                            "Movie.2020.1080p.BluRay.mkv")
    from emuwarez_uploadrr.services import uploadrr_contract
    assert uploadrr_contract.motivo_formato_no_subible(str(film)) is None
    assert not full_disc.is_full_disc(str(film))


def test_the_manual_folder_scan_names_a_disc_by_its_folder(isolated_db, tmp_path, monkeypatch):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.models import InstanceConfig
    from emuwarez_uploadrr.services.library import carpeta
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda p: None)
    library = tmp_path / "lib"
    _disc(library / "Dune.2021.1080p.BluRay")
    conn = connect(isolated_db / "e.db")
    init_db(conn)
    cur = conn.execute("INSERT INTO instances (name, type, url, api_key, enabled) VALUES ('Discos', 'carpeta', ?, '', 1)",
                       (str(library),))
    conn.commit()
    instance = InstanceConfig(id=cur.lastrowid, name="Discos", type="carpeta", url=str(library), api_key="")
    assert carpeta.escanear(conn, instance, visto="2026-12-09T00:00:00", tiene_filas=False) == (1, 0)
    row = conn.execute("SELECT item_type, title, year, source, path, external_id, size_bytes FROM library_items"
                       ).fetchone()
    # A rescan sees the same disc, at the same size (its largest stream's own size would make it a new file).
    assert carpeta.escanear(conn, instance, visto="2026-12-10T00:00:00", tiene_filas=True) == (1, 0)
    again = conn.execute("SELECT size_bytes, external_id FROM library_items").fetchall()
    conn.close()
    assert dict(row) == {"item_type": "movie", "title": "Dune", "year": 2021, "source": "Full BluRay",
                         "path": str(library / "Dune.2021.1080p.BluRay" / "BDMV" / "STREAM" / "00800.m2ts"),
                         "external_id": "peli:Dune.2021.1080p.BluRay", "size_bytes": DISC_SIZE}
    assert [tuple(r) for r in again] == [(DISC_SIZE, "peli:Dune.2021.1080p.BluRay")]


# ---------------------------------------------------------------------------
# The whole queue
# ---------------------------------------------------------------------------

@pytest.mark.usefixtures("ficheros_de_mentira")
@pytest.mark.parametrize("folder", ["lib", "uploads"])
def test_the_queue_hands_uploadrr_the_disc_folder(isolated_db, tmp_path, monkeypatch, folder):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services import upload_queue as uq, uploadrr_contract
    from emuwarez_uploadrr.services.settings import set_setting
    from emuwarez_uploadrr.services.upload_execution import _upload_concurrency_gate, validate_upload_job_start

    db_conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(db_conn)
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(tmp_path)])
    stream = _disc(tmp_path / folder / "Dune (2021)")
    db_conn.execute(
        "INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, path, "
        "size_bytes, audio_languages, tmdb_id, updated_at) VALUES ('movie', 'Dune', 'Disponible', 'Sin petición', "
        "'N/A', ?, 100, 'spa', '1', CURRENT_TIMESTAMP)", (str(stream),))
    job_id = db_conn.execute(
        "INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path, created_at, updated_at) "
        "VALUES (1, 'queued', 'queued', 'Dune', ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (str(stream), str(stream))).lastrowid
    (tmp_path / "U").mkdir()
    (tmp_path / "U" / "upload.py").write_text("")
    for k, v in (("emu.api_key", "a"), ("tmdb.api_key", "b"), ("uploadrr.path", str(tmp_path / "U"))):
        set_setting(db_conn, k, v)
    db_conn.commit()
    plan = {"status": "ready", "source_path": str(stream), "nombre": "Dune.2021.1080p.Full.BluRay",
            "proposal": {"year": 2021, "resolution": "1080p", "source": "Full BluRay"}}
    seen = {}

    def start(job_id, **_kw):
        seen.update(dict(db_conn.execute("SELECT prepared_path, status, remux_snapshot_json FROM upload_jobs "
                                         "WHERE id = ?", (job_id,)).fetchone()))
        seen["errors"] = validate_upload_job_start(job_id, conn=db_conn)["errors"]
        return {"error": None}

    with patch("emuwarez_uploadrr.services.upload_execution.start_upload_job", start), \
         patch("emuwarez_uploadrr.services.nomenclature.build_nomenclature_apply_plan", lambda *a, **k: plan):
        uq._run_queued_job(job_id)
    _upload_concurrency_gate.release()  # the queue hands its slot to Uploadrr's thread, which doesn't exist here
    failure = db_conn.execute("SELECT error_message FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()[0]
    db_conn.close()

    target = tmp_path / "uploads" / "EMU" / "Dune.2021.1080p.COMPLETE.BLURAY"
    if folder == "uploads":
        # Not linked next to itself, and nothing asks to delete it.
        assert failure.startswith("El disco ya está en la carpeta de subidas") and "bórralo" not in failure
        assert not target.exists() and not seen
        assert sorted(p.name for p in stream.parent.iterdir()) == ["00001.m2ts", "00800.m2ts"]
        return
    assert seen.get("status") == "ready", failure
    assert seen["prepared_path"] == str(target) and seen["errors"] == []
    assert "es un disco completo" in seen["remux_snapshot_json"]
    assert os.path.samefile(target / "BDMV" / "STREAM" / "00800.m2ts", stream)
    # The library's disc is as it was.
    assert sorted(p.name for p in stream.parent.iterdir()) == ["00001.m2ts", "00800.m2ts"]


def test_a_retry_reuses_a_disc_folder_that_is_still_there(tmp_path):
    from emuwarez_uploadrr.services.upload_queue import _huella_de, _motivo_preparacion_cambiada
    stream = _disc(tmp_path / "Dune")
    target = tmp_path / "uploads" / "Dune.Full.BluRay"
    files = [(1, str(stream), "Dune.Full.BluRay")]
    previous = {"prepared_path": str(target), "remux_snapshot_json": '{"omitida": "es un disco completo"}',
                "huellas_preparacion_json": '{"Dune.Full.BluRay": %s}' % __import__("json").dumps(_huella_de(str(stream)))}
    assert _motivo_preparacion_cambiada(previous, str(target), files, False) == (
        "el disco de la carpeta de subidas ya no es el de la biblioteca")
    upload_folder.prepare_disc_folder("Dune.Full.BluRay", str(tmp_path / "Dune"), root=str(tmp_path / "uploads"))
    assert _motivo_preparacion_cambiada(previous, str(target), files, False) is None
    # A file of the disc replaced (or added) while the main stream stays the same: the tree is redone.
    (tmp_path / "Dune" / "BDMV" / "index.bdmv").unlink()
    (tmp_path / "Dune" / "BDMV" / "index.bdmv").write_bytes(b"INDX2")
    assert _motivo_preparacion_cambiada(previous, str(target), files, False) == (
        "el disco de la carpeta de subidas ya no es el de la biblioteca")


def test_an_unreadable_disc_stops_the_manual_folder_scan(tmp_path, monkeypatch):
    from emuwarez_uploadrr.integrations.base import IntegrationError
    from emuwarez_uploadrr.services.library import carpeta
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    _disc(tmp_path / "Dune (2021)")
    (tmp_path / "Arrival (2016).mkv").write_bytes(b"x")
    real = os.scandir

    def scandir(folder):
        if str(folder).endswith("STREAM"):
            raise PermissionError(13, "Permission denied", folder)
        return real(folder)

    monkeypatch.setattr(full_disc.os, "scandir", scandir)
    # Taking the disc for gone would prune its confirmed row while the other film still scans.
    with pytest.raises(IntegrationError):
        carpeta._videos(str(tmp_path))


def test_a_rescan_keeps_a_disc_s_confirmation_when_another_stream_becomes_the_largest(isolated_db, tmp_path,
                                                                                         monkeypatch):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.models import InstanceConfig
    from emuwarez_uploadrr.services.library import carpeta
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda p: None)
    library = tmp_path / "lib"
    _disc(library / "Dune (2021)")
    conn = connect(isolated_db / "e.db")
    init_db(conn)
    cur = conn.execute("INSERT INTO instances (name, type, url, api_key, enabled) VALUES ('Discos', 'carpeta', ?, '', 1)",
                       (str(library),))
    conn.commit()
    instance = InstanceConfig(id=cur.lastrowid, name="Discos", type="carpeta", url=str(library), api_key="")
    carpeta.escanear(conn, instance, visto="2026-12-09T00:00:00", tiene_filas=False)
    conn.execute("UPDATE library_items SET tmdb_id = '438631', title = 'Dune' WHERE item_type = 'movie'")
    conn.commit()
    (library / "Dune (2021)" / "BDMV" / "STREAM" / "00900.m2ts").write_bytes(b"x" * 900)
    carpeta.escanear(conn, instance, visto="2026-12-10T00:00:00", tiene_filas=True)
    row = conn.execute("SELECT tmdb_id, path FROM library_items WHERE item_type = 'movie'").fetchone()
    conn.close()
    assert row["tmdb_id"] == "438631" and row["path"].endswith("00900.m2ts")


def test_a_reused_disc_preparation_is_logged_as_the_disc():
    from emuwarez_uploadrr.services.upload_queue import _lo_preparado
    assert _lo_preparado([(1, "/m/Dune/BDMV/STREAM/00800.m2ts", "Dune")], False) == "el disco"
    assert _lo_preparado([(1, "/m/Dune.mkv", "Dune")], False) == "el archivo"
    assert _lo_preparado([(1, "/s/a.mkv", "a"), (2, "/s/b.mkv", "b")], True) == "2 capítulo(s)"

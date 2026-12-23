"""Behaviour of the upload path that breaking the code on purpose showed no test was watching."""
from __future__ import annotations

import json
import os
from unittest.mock import patch

import pytest

from emuwarez_uploadrr.services import media_info_service, season_pack, upload_folder
from emuwarez_uploadrr.services import upload_checks as uc
from emuwarez_uploadrr.services.settings import set_setting
from emuwarez_uploadrr.services.upload_execution import _run_uploadrr_subprocess, get_upload_job
from tests.test_audio_sin_idioma import _check, _pelicula, pistas  # noqa: F401 (fixture)
from tests.test_spam_signatures import FINDINGS
from tests.test_upload_execution import _insert_job, _make_mock_proc, db_conn  # noqa: F401 (fixture)

_SHARED_FIXTURES = (db_conn, pistas)


@pytest.fixture(autouse=True)
def uploads_root(tmp_path, monkeypatch):
    root = tmp_path / "uploads"
    root.mkdir()
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(root))
    return root


# --- qBittorrent -------------------------------------------------------------------------------------------------

def _run_with_output(db_conn, tmp_path, *lines: str) -> tuple[str, str]:
    """(job status, status of its qBittorrent phase) after an Uploadrr that prints `lines` and exits 0."""
    set_setting(db_conn, "qbit.url", "http://qbit.local:8080")
    db_conn.commit()
    src = tmp_path / "movie.mkv"
    src.write_bytes(b"\x00" * 10)
    jid = _insert_job(db_conn, source_path=str(src))
    with patch("subprocess.Popen", return_value=_make_mock_proc(returncode=0, stdout_lines=list(lines))):
        _run_uploadrr_subprocess(jid, {"executable": "/usr/bin/python3", "args": ["/fake/upload.py", str(src)],
                                       "cwd": str(tmp_path), "command_preview": "python3 upload.py movie.mkv"}, [])
    job = get_upload_job(jid, conn=db_conn)
    state = json.loads(db_conn.execute("SELECT progress_json FROM upload_jobs WHERE id = ?", (jid,)).fetchone()[0])
    return job["status"], {p["key"]: p for p in state["phases"]}["qbittorrent_add"]["status"]


ADD_FAILED = "Torrent client add failed: Failed to connect to qBittorrent. Connection refused"


def test_a_client_that_fails_and_then_adds_the_torrent_ends_well(db_conn, tmp_path):
    status, phase = _run_with_output(db_conn, tmp_path, "Torrent uploaded successfully",
                                     "Adding and rechecking torrent", ADD_FAILED, "Added to: qBittorrent")
    assert (status, phase) == ("completed", "done")


# --- Checks before uploading -------------------------------------------------------------------------------------

def test_a_file_of_the_uploads_folder_can_be_renamed(db_conn, uploads_root, pistas):
    pistas({"language": "spa"})
    checks = uc.run_upload_checks(db_conn, _pelicula(db_conn, uploads_root, "spa"), scope="content")
    assert _check(checks, "renameable")["status"] == "ok"


def test_an_uploads_folder_without_write_permission_stops_the_checks(db_conn, uploads_root, pistas, monkeypatch):
    pistas({"language": "spa"})
    item = _pelicula(db_conn, uploads_root, "spa")
    real = os.access
    monkeypatch.setattr(os, "access", lambda path, mode, **kw: (
        False if mode & os.W_OK and str(path) == str(uploads_root) else real(path, mode, **kw)))
    # The hard link check writes a probe in the same folder and would stop first: here only the rename is at stake.
    monkeypatch.setattr(upload_folder, "check_link", lambda *_a, **_k: {"ok": True, "tipo": "duro"})
    checks = uc.run_upload_checks(db_conn, item, scope="content")
    assert checks["ready"] is False
    assert (checks["checks"][-1]["id"], checks["checks"][-1]["status"]) == ("renameable", "fail")


def test_the_button_to_change_the_track_mode_only_shows_when_that_is_the_cause(db_conn, tmp_path, pistas):
    pistas({"language": "und"})
    item = _pelicula(db_conn, tmp_path, "UND")
    set_setting(db_conn, "remux.track_mode", "reordenar_y_renombrar")
    db_conn.commit()
    assert not _check(uc.run_upload_checks(db_conn, item, scope="content"), "idioma_audio").get("fix")
    set_setting(db_conn, "remux.track_mode", "ninguno")
    db_conn.commit()
    assert _check(uc.run_upload_checks(db_conn, item, scope="content"), "idioma_audio")["fix"] == "tracks_mode_none"


@pytest.mark.parametrize("extension, mode, noticed", [
    ("mkv", "reordenar_y_renombrar", False),  # preparing the upload rewrites the title: nothing to tell
    ("mkv", "ninguno", True),
    ("mp4", "reordenar_y_renombrar", True),   # the title of an MP4 is never rewritten
])
def test_a_signature_in_a_pack_s_title_is_only_kept_quiet_if_it_will_be_rewritten(
        db_conn, tmp_path, monkeypatch, extension, mode, noticed):
    set_setting(db_conn, "remux.track_mode", mode)
    episode = tmp_path / f"S01E01.{extension}"
    episode.write_bytes(b"x" * 2048)
    title = [f for f in FINDINGS if f["kind"] == "title"]
    assert title
    monkeypatch.setattr(media_info_service, "cached_track_notices", lambda path: {"spam_signatures": title})
    monkeypatch.setattr(season_pack, "build_season_pack_plan", lambda item_id, **kw: {
        "status": "valid", "errors": [], "pack_folder": str(tmp_path), "source": "WEB-DL",
        "episodes": [{"source_path": str(episode), "episode_number": 1, "release_group": "GRUPO"}]})
    item = db_conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, season_number,
                                      updated_at)
           VALUES ('season', 'Serie - Temporada 1', 'Disponible', '', 'N/A', 1, CURRENT_TIMESTAMP)""").lastrowid
    db_conn.commit()
    ids = [c["id"] for c in uc.run_upload_checks(db_conn, item, scope="content")["checks"]]
    assert ("spam_signatures" in ids) is noticed


def test_the_progress_of_an_item_never_checked_is_empty():
    assert uc.get_checks_progress(987654321) == {"checks": [], "done": False, "ready": False}

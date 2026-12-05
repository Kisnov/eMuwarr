"""The track remux plan and the internal MKV title in English (emuwarez_uploadrr/i18n/en/checks_mkv.py)."""
from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

from emuwarez_uploadrr.i18n import set_language


def _conn(tmp_path):
    from emuwarez_uploadrr.database import connect, init_db
    os.environ["CONFIG_DIR"] = str(tmp_path)
    conn = connect(str(tmp_path / "db.sqlite3"))
    init_db(conn)
    return conn


def _item(conn, prepared_path=None):
    conn.execute("INSERT INTO library_items (title, item_type, local_status, prepared_path) VALUES (?,?,?,?)",
                 ("Movie", "movie", "downloaded", prepared_path))
    conn.commit()
    return conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]


def test_a_missing_file_is_reported_in_english_and_keeps_the_batch_brake_marker(tmp_path):
    from emuwarez_uploadrr.services.mkv_remux import build_remux_plan
    set_language("en")
    conn = _conn(tmp_path)
    item_id = _item(conn, prepared_path=str(tmp_path / "Gone.mkv"))
    result = build_remux_plan(item_id, conn=conn)
    assert result["status"] == "blocked"
    assert result["errors"] == [f"The file does not exist or is not accessible: {tmp_path / 'Gone.mkv'}"]


def test_a_file_that_is_not_mkv_is_reported_in_english(tmp_path):
    from emuwarez_uploadrr.services.mkv_remux import build_remux_plan
    set_language("en")
    conn = _conn(tmp_path)
    item_id = _item(conn, prepared_path=str(tmp_path / "Film.mp4"))
    assert build_remux_plan(item_id, conn=conn)["errors"] == ["The file is not .mkv: .mp4"]


def test_without_mkvmerge_the_plan_says_so_in_english(tmp_path):
    from emuwarez_uploadrr.services.mkv_remux import build_remux_plan
    set_language("en")
    mkv = tmp_path / "Film.2024.mkv"
    mkv.write_bytes(b"fake mkv")
    conn = _conn(tmp_path)
    item_id = _item(conn, prepared_path=str(mkv))
    with patch("emuwarez_uploadrr.services.mkv_remux.check_mkvmerge_available",
               return_value={"available": False, "path": None}):
        result = build_remux_plan(item_id, conn=conn)
    assert result["errors"] == ["mkvmerge is not installed. Install mkvtoolnix to reorder/rename tracks."]


def test_the_confirmation_prompt_is_in_english(tmp_path):
    from emuwarez_uploadrr.services.mkv_remux import REMUX_CONFIRMATION_TOKEN, apply_remux
    set_language("en")
    mkv = tmp_path / "Film.2024.mkv"
    mkv.write_bytes(b"fake mkv")
    conn = _conn(tmp_path)
    item_id = _item(conn, prepared_path=str(mkv))
    tracks = {"tracks": [{"id": 0, "type": "video", "codec": "AVC", "properties": {"pixel_dimensions": "1920x1080"}},
                         {"id": 1, "type": "audio", "codec": "AC-3", "properties": {"language": "eng"}}]}
    with patch("emuwarez_uploadrr.services.mkv_remux.check_mkvmerge_available",
               return_value={"available": True, "path": "/usr/bin/mkvmerge"}), \
         patch("emuwarez_uploadrr.services.mkv_remux.read_tracks_json", return_value={"ok": True, "data": tracks}):
        result = apply_remux(item_id, dry_run=False, apply=True, confirmation="wrong", conn=conn)
    assert result["status"] == "blocked"
    assert result["errors"] == [f"To reorder/rename tracks you must confirm by typing: {REMUX_CONFIRMATION_TOKEN}"]


def test_the_track_names_written_into_the_file_stay_in_spanish():
    from emuwarez_uploadrr.services.mkv_remux import lang_display_name
    set_language("en")
    assert lang_display_name("spa") == "Español (Castellano)"


def test_the_internal_title_refusals_are_in_english(tmp_path):
    from emuwarez_uploadrr.services.mkv_title import TITULO_CON_NINGUNO, preview_internal_title_update
    set_language("en")
    conn = _conn(tmp_path)
    assert preview_internal_title_update(9999, conn=conn)["errors"] == [
        "No prepared_path available. Apply the naming first."]

    mkv = tmp_path / "Film (2024).mkv"
    mkv.write_bytes(b"fake mkv")
    item_id = _item(conn, prepared_path=str(mkv))
    with patch("emuwarez_uploadrr.services.mkv_remux.modo_pistas", return_value="ninguno"), \
         patch("emuwarez_uploadrr.services.mkv_title.check_mkvpropedit_available",
               return_value={"available": True, "path": "/usr/bin/mkvpropedit"}):
        result = preview_internal_title_update(item_id, conn=conn)
    assert result["warnings"] == ["Rename/Sort tracks is set to None: the internal title is not touched."]
    assert TITULO_CON_NINGUNO not in result["warnings"]  # the constant stays Spanish; it is translated when sent


def test_a_failed_mkvpropedit_without_output_is_stored_in_english(tmp_path):
    from emuwarez_uploadrr.services.mkv_title import MKV_CONFIRMATION_TOKEN, apply_internal_title_update
    set_language("en")
    mkv = tmp_path / "Film (2024).mkv"
    mkv.write_bytes(b"fake mkv")
    conn = _conn(tmp_path)
    item_id = _item(conn, prepared_path=str(mkv))
    conn.execute("INSERT INTO nomenclature_proposals (library_item_id, status) VALUES (?, 'draft')", (item_id,))
    conn.commit()
    with patch("subprocess.run", return_value=MagicMock(returncode=2, stdout="", stderr="")), \
         patch("emuwarez_uploadrr.services.mkv_title.check_mkvpropedit_available",
               return_value={"available": True, "path": "/usr/bin/mkvpropedit"}):
        result = apply_internal_title_update(item_id, dry_run=False, apply=True,
                                             confirmation=MKV_CONFIRMATION_TOKEN, conn=conn)
    assert result["status"] == "error"
    assert result["errors"] == ["mkvpropedit exited with code 2"]
    stored = conn.execute("SELECT internal_title_status, internal_title_error FROM nomenclature_proposals "
                          "WHERE library_item_id = ?", (item_id,)).fetchone()
    assert (stored["internal_title_status"], stored["internal_title_error"]) == ("error", "mkvpropedit exited with code 2")

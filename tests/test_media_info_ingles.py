"""The MediaInfo report in English: the app's own wording is translated, MediaInfo's data is not."""
from __future__ import annotations

import json
import pathlib
from unittest.mock import patch

from emuwarez_uploadrr.i18n import set_language
from emuwarez_uploadrr.services import media_info_service as svc

_INFO = {"media": {"track": [
    {"@type": "General"},
    {"@type": "Video", "Format": "AVC", "Width": "1920", "Height": "1080", "Writing_library": "x264 core 164",
     "Encoded_Library_Settings": "cabac=1 / ref=4 / rc=2pass / bitrate=8000"},
    {"@type": "Audio", "Format": "E-AC-3", "Language": "eng"},
    {"@type": "Audio", "Format": "E-AC-3", "Language": "spa"},
    {"@type": "Text", "Language": "spa"},
]}}


def _report(f: pathlib.Path) -> dict:
    with patch.object(svc, "mediainfo_available", return_value=True), \
         patch.object(svc.media_probe, "run_mediainfo_json", return_value=_INFO):
        return svc.build_mediainfo_report(str(f))


def _file(tmp_path: pathlib.Path) -> pathlib.Path:
    f = tmp_path / "Movie.2020.1080p.mkv"
    f.write_bytes(b"x")
    return f


def test_the_rows_are_labelled_in_english(tmp_path):
    set_language("en")
    report = _report(_file(tmp_path))
    by_field = {r["field"]: r for r in report["rows"]}
    assert list(by_field) == ["Resolution", "Source", "HDR/DV", "Video codec", "Audio 1", "Audio 2",
                              "Audio (eMuwarez)", "Subtitles"]
    assert by_field["Audio (eMuwarez)"]["mediainfo"] == "2 track(s)"
    assert "analyses the file's audio and bitrate" in by_field["Source"]["help"]
    # What MediaInfo itself says (formats, codecs) and the tracker tokens are data: they do not change.
    assert by_field["Video codec"]["mediainfo"] == "AVC (x264)" and by_field["Video codec"]["emu"] == "x264"
    assert by_field["Subtitles"]["emu"] == "SUBS"
    assert by_field["Audio 1"]["mediainfo"] == "E-AC-3 eng"


def test_the_bitrate_table_is_in_english(tmp_path):
    set_language("en")
    table = _report(_file(tmp_path))["source_signals"]["bitrate_table"]
    assert [row["source"] for row in table] == ["Full BluRay", "BDRemux", "BluRay", "MHD", "WEB-DL", "WEBRip", "HDTV"]
    remux = table[1]
    assert remux["bitrate"].startswith("≥ ") and "with lossless audio" in remux["bitrate"]
    assert "{mbps}" not in json.dumps(table)
    assert "lossy audio" in table[-1]["bitrate"] and table[-1]["bitrate"].startswith("< ")


def test_the_messages_when_there_is_no_report_are_in_english(tmp_path):
    set_language("en")
    assert svc.build_mediainfo_report("")["message"] == "The item has no file path."
    with patch.object(svc, "mediainfo_available", return_value=True):
        message = svc.build_mediainfo_report(str(tmp_path / "missing.mkv"))["message"]
    assert message == f"File not accessible from the app: {tmp_path / 'missing.mkv'}"
    with patch.object(svc, "mediainfo_available", return_value=False):
        assert "not installed in this environment" in svc.build_mediainfo_report(str(tmp_path / "a.mkv"))["message"]


def test_the_cached_report_follows_the_language(tmp_path):
    """The report is cached per file: switching the interface language must not serve the other language's text."""
    f = _file(tmp_path)
    spanish = _report(f)
    set_language("en")
    english = _report(f)
    set_language("es")
    assert [r["field"] for r in spanish["rows"]][0] == "Resolución"
    assert [r["field"] for r in english["rows"]][0] == "Resolution"
    assert _report(f) == spanish


def test_the_nomenclature_reads_the_rows_in_english_too(tmp_path):
    """nomenclature.py looks the codec and subtitle rows up by their label: it must find them in either language."""
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.nomenclature import build_nomenclature_proposal

    f = _file(tmp_path)
    conn = connect(tmp_path / "t.db")
    init_db(conn)
    item_id = conn.execute(
        "INSERT INTO library_items (item_type, title, local_status, request_status, path) "
        "VALUES ('movie', 'Movie', 'Disponible', 'Sin petición', ?)", (str(f),)).lastrowid
    conn.commit()

    def proposal(language: str) -> dict:
        set_language(language)
        svc._REPORT_CACHE.clear()
        with patch.object(svc, "mediainfo_available", return_value=True), \
             patch.object(svc.media_probe, "run_mediainfo_json", return_value=_INFO):
            return build_nomenclature_proposal(item_id, conn=conn, guardar=False)

    es, en = proposal("es"), proposal("en")
    conn.close()
    assert es["video_codec"] == "x264" and es["subtitle_summary"] == "SUBS"
    assert (en["video_codec"], en["subtitle_summary"]) == (es["video_codec"], es["subtitle_summary"])


def test_a_report_built_while_the_language_changes_is_not_cached(tmp_path):
    f = _file(tmp_path)
    svc._REPORT_CACHE.clear()
    real = svc.media_probe.run_mediainfo_json

    def switch(path):
        set_language("en")
        return real.__wrapped__(path) if hasattr(real, "__wrapped__") else _INFO

    with patch.object(svc, "mediainfo_available", return_value=True), \
         patch.object(svc.media_probe, "run_mediainfo_json", side_effect=switch):
        svc.build_mediainfo_report(str(f))
    assert len(svc._REPORT_CACHE) == 0

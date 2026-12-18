"""The upload rules read a plain file's own languages: Radarr/Sonarr can't tell es-419 from Castilian."""
from __future__ import annotations

import os

from emuwarez_uploadrr.services import media_info_service, media_probe
from emuwarez_uploadrr.services.tracker_rules import rules_for


def _info(*subs: dict) -> dict:
    return {"media": {"track": [
        {"@type": "General"},
        {"@type": "Video", "Format": "AVC"},
        {"@type": "Audio", "Language": "en-US", "Format": "E-AC-3"},
        *({"@type": "Text", **s} for s in subs),
    ]}}


def test_an_es419_subtitle_track_reads_as_latin_american(tmp_path):
    f = tmp_path / "peli.mkv"; f.write_bytes(b"x")
    summary = media_info_service._summary_of(
        _info({"Language": "es-419", "Title": "Latin American"}, {"Language": "en-US", "Title": "SDH"}), str(f))
    assert summary["audio_languages"] == "ENG"
    assert summary["subtitle_languages"] == "LAT / ENG"


def test_the_file_s_languages_win_over_the_library_s(monkeypatch):
    monkeypatch.setattr(media_info_service, "read_media_info_summary",
                        lambda p: {"audio_languages": "ENG", "subtitle_languages": "LAT / ENG"})
    item = {"path": "/m/Wildwood.mkv", "audio_languages": "eng", "subtitle_languages": "spa / eng"}
    read = media_info_service.with_file_languages(item)
    assert read["subtitle_languages"] == "LAT / ENG" and item["subtitle_languages"] == "spa / eng"
    # Latin American subtitles are fine for eMuwarez (only the audio must be Castilian); Latin American audio is not.
    assert rules_for("emu", read, anime=False).permitido
    latin_audio = {**item, "audio_languages": "spa", "subtitle_languages": None}
    monkeypatch.setattr(media_info_service, "read_media_info_summary",
                        lambda p: {"audio_languages": "LAT", "subtitle_languages": None})
    assert rules_for("emu", latin_audio, anime=False).permitido  # what the library alone says
    assert not rules_for("emu", media_info_service.with_file_languages(latin_audio), anime=False).permitido


def test_without_a_read_the_library_s_languages_stay(monkeypatch):
    item = {"path": "/m/Peli.mkv", "audio_languages": "spa", "subtitle_languages": None}
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda p: None)
    assert media_info_service.with_file_languages(item) == item
    # A read that found no audio (a broken or unread file) is not evidence either.
    monkeypatch.setattr(media_info_service, "read_media_info_summary",
                        lambda p: {"audio_languages": None, "subtitle_languages": None})
    assert media_info_service.with_file_languages(item) == item
    assert media_info_service.with_file_languages({"path": None, "audio_languages": "spa"})["audio_languages"] == "spa"


def test_a_file_is_read_once_until_it_changes(tmp_path, monkeypatch):
    f = tmp_path / "peli.mkv"; f.write_bytes(b"x")
    calls = []
    monkeypatch.setattr(media_probe, "run_mediainfo_json",
                        lambda p: calls.append(p) or _info({"Language": "es-419"}))
    first = media_info_service._read_with_mediainfo(str(f))
    first["subtitle_languages"] = "changed by a caller"
    assert media_info_service._read_with_mediainfo(str(f))["subtitle_languages"] == "LAT"
    assert len(calls) == 1
    f.write_bytes(b"xy")
    os.utime(f, (1, 1))
    media_info_service._read_with_mediainfo(str(f))
    assert len(calls) == 2


def test_the_prepared_file_is_read_but_a_disc_from_the_library(monkeypatch):
    read = []
    monkeypatch.setattr(media_info_service, "read_media_info_summary",
                        lambda p: read.append(p) or {"audio_languages": "LAT", "subtitle_languages": None})
    peli = {"path": "/m/Peli.mkv", "audio_languages": "spa"}
    leido = media_info_service.with_prepared_file_languages(peli, "/up/Peli.mkv")
    assert leido == {"path": "/m/Peli.mkv", "audio_languages": "LAT", "subtitle_languages": None}  # only languages
    assert read == ["/up/Peli.mkv"]
    # Nothing prepared yet: the library file.
    media_info_service.with_prepared_file_languages(peli, None)
    assert read[-1] == "/m/Peli.mkv"
    # A disc folder's link in the uploads folder needn't look like a disc: its languages come from the library's.
    monkeypatch.setattr(media_info_service, "is_full_disc", lambda p: p.startswith("/m/"))
    monkeypatch.setattr(media_info_service, "disc_folder_root", lambda p: p)
    media_info_service.with_prepared_file_languages({"path": "/m/Disco", "audio_languages": "spa"}, "/up/Disco")
    assert read[-1] == "/m/Disco"


def test_a_report_read_fills_the_summary_cache(tmp_path, monkeypatch):
    """The season plan reads each episode's report, then its languages: one MediaInfo run per file, not two."""
    f = tmp_path / "S01E01.mkv"; f.write_bytes(b"x")
    calls = []
    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: True)
    monkeypatch.setattr(media_probe, "run_mediainfo_json", lambda p: calls.append(p) or _info({"Language": "es-419"}))
    media_info_service.build_mediainfo_report(str(f))
    assert media_info_service._read_with_mediainfo(str(f))["subtitle_languages"] == "LAT"
    assert len(calls) == 1


def test_a_file_replaced_during_the_report_read_is_not_cached(tmp_path, monkeypatch):
    """Radarr can replace the file while MediaInfo reads it: the old languages never go under the new file's stamp."""
    f = tmp_path / "Peli.mkv"; f.write_bytes(b"x")
    calls = []

    def lee_y_sustituye(p):
        calls.append(p)
        if len(calls) == 1:
            f.write_bytes(b"replaced")
        return _info({"Language": "es-419"})
    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: True)
    monkeypatch.setattr(media_probe, "run_mediainfo_json", lee_y_sustituye)
    media_info_service.build_mediainfo_report(str(f))
    media_info_service._read_with_mediainfo(str(f))
    assert len(calls) == 2  # read again: nothing was kept for the replacement

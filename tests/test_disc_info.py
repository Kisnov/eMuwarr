"""A Blu-ray's codecs, resolution and languages come from its main title: libbluray finds it, MediaInfo reads it."""
import shutil
import subprocess
from pathlib import Path

import pytest

from emuwarez_uploadrr.services import disc_info, media_info_service, media_probe
from tests.synthetic_bluray import make_disc

# 1080p AVC, Spanish E-AC-3 5.1 and English AC-3 2.0, in that playlist order.
STREAMS = [(0x1011, 0x1B, 6, ""), (0x1100, 0x84, 6, "spa"), (0x1101, 0x81, 3, "eng")]
FFMPEG = ["-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=24000/1001", "-f", "lavfi", "-i", "sine=sample_rate=48000",
          "-filter_complex", "[1]aformat=channel_layouts=5.1,asplit=2[a][b];[b]pan=stereo|c0=c0|c1=c1[c]",
          "-map", "0:v", "-map", "[a]", "-map", "[c]",
          "-c:v", "libx264", "-preset", "ultrafast", "-b:v", "8M", "-c:a:0", "eac3", "-c:a:1", "ac3"]


def _libbluray() -> bool:
    import ctypes.util
    return ctypes.util.find_library("bluray") is not None


needs_tools = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("mediainfo") and _libbluray()),
    reason="needs ffmpeg, mediainfo and libbluray")


@pytest.fixture(autouse=True)
def _empty_cache():
    disc_info._CACHE.clear()
    yield
    disc_info._CACHE.clear()


@pytest.fixture(scope="module")
def disc(tmp_path_factory) -> Path:
    return make_disc(tmp_path_factory.mktemp("bd") / "Dune (2021)", FFMPEG, STREAMS)


def _check_report(path: str):
    report = media_info_service.build_mediainfo_report(path)
    assert report["available"] and report["resolution"] == "1080p"
    emu = {row["field"]: row["emu"] for row in report["rows"]}
    # A disc is never a hand encode: AVC even though x264 made this one.
    assert emu["Códec de vídeo"] == "AVC"
    assert report["audio_summary"] == "ESP DD+ 5.1 ENG DD 2.0"
    assert report["pistas_sin_idioma"] == []
    summary = media_info_service.read_media_info_summary(path)
    assert summary == {"video_codec": "AVC", "audio_codec": "DD+ / DD", "audio_languages": "ESP / ENG",
                       "subtitle_languages": None}
    assert media_info_service.read_resolution(path) == "1080p"


@needs_tools
def test_the_helper_finds_the_main_title_and_its_streams(disc):
    title = disc_info.main_title(str(disc.parents[2]))
    assert title["playlist"] == 800 and title["duration"] == 2
    assert [(s["pid"], s["language"]) for s in title["audio"]] == [(0x1100, "spa"), (0x1101, "eng")]
    assert title["video"][0]["format"] == 6  # 1080p


@needs_tools
def test_a_disc_folder_is_named_from_its_main_playlist(disc):
    _check_report(str(disc))


@needs_tools
@pytest.mark.skipif(not shutil.which("genisoimage"), reason="needs genisoimage for a UDF image")
def test_an_iso_is_named_from_a_sample_of_its_main_title(disc, tmp_path, monkeypatch):
    iso = tmp_path / "Dune.2021.iso"
    subprocess.run(["genisoimage", "-quiet", "-udf", "-o", str(iso), str(disc.parents[2])], check=True)
    samples = tmp_path / "tmp"
    samples.mkdir()
    monkeypatch.setattr(disc_info.tempfile, "tempdir", str(samples))
    _check_report(str(iso))
    assert not list(samples.iterdir())  # the sample is gone


def test_a_disc_libbluray_cant_open_gives_nothing(monkeypatch, tmp_path):
    def run(args, **_kwargs):
        return subprocess.CompletedProcess(args, 1, "", "disc.c: error opening file BDMV/index.bdmv\nno main title: x\n")

    monkeypatch.setattr(disc_info.subprocess, "run", run)
    assert disc_info.main_title(str(tmp_path)) is None
    monkeypatch.setattr(disc_info.subprocess, "run", lambda args, **k: subprocess.CompletedProcess(args, 0, "{", ""))
    assert disc_info.main_title(str(tmp_path)) is None
    monkeypatch.setattr(disc_info.subprocess, "run", lambda args, **k: (_ for _ in ()).throw(OSError("no python")))
    assert disc_info.main_title(str(tmp_path)) is None


def test_the_playlist_gives_each_track_its_language_by_pid():
    title = {"playlist": 800, "audio": [{"pid": 4353, "language": "eng"}, {"pid": 4352, "language": "spa"}],
             "subtitles": [{"pid": 4608, "language": "spa"}]}
    info = {"media": {"track": [
        {"@type": "General"}, {"@type": "Video", "ID": "4113"},
        {"@type": "Audio", "ID": "4352"}, {"@type": "Audio", "ID": "4353", "Language": "fr"},
        {"@type": "Audio", "ID": "6656"},  # picture-in-picture commentary: not in the playlist
        {"@type": "Text", "ID": "4608"}]}}
    tracks = disc_info._with_playlist_languages(info, title)["media"]["track"]
    assert [(t["@type"], t.get("ID"), t.get("Language")) for t in tracks] == [
        ("General", None, None), ("Video", "4113", None), ("Audio", "4352", "spa"),
        ("Audio", "4353", "eng"),  # the playlist's, over what MediaInfo read
        ("Text", "4608", "spa")]
    assert disc_info._with_playlist_languages(info, {"playlist": 1}) == info


def test_the_languages_keep_the_playlist_order():
    title = {"audio": [{"language": "spa"}, {"language": None}, {"language": "eng"}, {"language": "spa"}],
             "subtitles": []}
    assert disc_info.languages(title) == {"video_codec": None, "audio_codec": None,
                                          "audio_languages": "ESP / UND / ENG", "subtitle_languages": None}
    assert disc_info.languages(None) is None


def test_only_a_disc_that_was_read_is_cached(monkeypatch, tmp_path):
    iso = tmp_path / "Dune.iso"
    iso.write_bytes(b"x")
    answers = [({"playlist": 800}, None), ({"playlist": 800}, {"media": {}})]
    monkeypatch.setattr(disc_info, "_read", lambda path, root: answers.pop(0))
    assert disc_info.read(str(iso)) == ({"playlist": 800}, None)
    assert disc_info.read(str(iso)) == ({"playlist": 800}, {"media": {}})
    assert disc_info.read(str(iso)) == ({"playlist": 800}, {"media": {}})  # cached: no third answer needed
    assert disc_info.read(str(tmp_path / "Dune.mkv")) == (None, None)


def test_without_mediainfo_a_disc_still_has_its_languages(monkeypatch, tmp_path):
    iso = tmp_path / "Dune.iso"
    iso.write_bytes(b"x")
    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: False)
    monkeypatch.setattr(disc_info, "main_title", lambda root: {"audio": [{"language": "spa"}], "subtitles": []})
    assert media_info_service.read_media_info_summary(str(iso))["audio_languages"] == "ESP"


def test_a_disc_mediainfo_cant_read_keeps_the_playlist_languages(monkeypatch, tmp_path):
    from tests.test_full_disc_folder import _disc
    stream = _disc(tmp_path / "Dune")
    title = {"playlist": 800, "audio": [{"pid": 4352, "language": "spa"}], "subtitles": []}
    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: True)
    monkeypatch.setattr(disc_info, "read", lambda path: (title, None))
    monkeypatch.setattr(media_info_service, "_read_with_mediainfo", lambda p: {
        "video_codec": "AVC", "audio_codec": "DTS-HD MA", "audio_languages": "UND", "subtitle_languages": None})
    # A stream of a disc folder: MediaInfo of the stream itself, with the playlist's languages.
    assert media_info_service.read_media_info_summary(str(stream)) == {
        "video_codec": "AVC", "audio_codec": "DTS-HD MA", "audio_languages": "ESP", "subtitle_languages": None}
    # An ISO has no stream to fall back on: the languages alone.
    iso = tmp_path / "Dune.iso"
    iso.write_bytes(b"x")
    assert media_info_service.read_media_info_summary(str(iso))["audio_languages"] == "ESP"


def test_a_disc_s_video_codec_ignores_its_encoder():
    video = {"Format": "AVC", "Encoded_Library": "x264 - core 164"}
    assert media_probe.detect_video_codec(video, Path("/m/Dune.iso")) == "AVC"
    assert media_probe.detect_video_codec(video, Path("/m/Dune/BDMV/STREAM/00800.m2ts")) == "AVC"
    assert media_probe.detect_video_codec(video, Path("/m/Dune.mkv")) == "x264"


def test_a_track_id_with_its_hex_still_matches_its_pid():
    assert disc_info._pid({"ID": "4352 (0x1100)"}) == 4352
    assert disc_info._pid({"ID": "4352"}) == 4352
    assert disc_info._pid({"ID": ""}) is None


def test_mediainfo_failing_on_the_title_keeps_the_title(monkeypatch, tmp_path):
    from tests.test_full_disc_folder import _disc
    stream = _disc(tmp_path / "Dune")
    title = {"playlist": 800, "audio": [{"pid": 4352, "language": "spa"}], "subtitles": []}
    monkeypatch.setattr(disc_info, "main_title", lambda root, sample=None: title)
    monkeypatch.setattr(media_probe, "run_mediainfo_json", lambda p: (_ for _ in ()).throw(RuntimeError("timeout")))
    assert disc_info.read(str(stream)) == (title, None)


# The helper runs in its own process in the app; here it also runs in this one, so its code is measured.
@needs_tools
def test_the_helper_writes_its_title_and_a_sample(disc, tmp_path, capsys):
    import json

    from emuwarez_uploadrr.services import bluray_title
    sample = tmp_path / "titulo.m2ts"
    assert bluray_title.main(["helper", str(disc.parents[2]), str(sample), "200000"]) == 0
    title = json.loads(capsys.readouterr().out)
    assert title["playlist"] == 800 and [s["language"] for s in title["audio"]] == ["spa", "eng"]
    assert 0 < title["sample"] == sample.stat().st_size


@pytest.mark.skipif(not _libbluray(), reason="needs libbluray")
def test_the_helper_says_why_it_has_no_title(tmp_path, capsys):
    from emuwarez_uploadrr.services import bluray_title
    assert bluray_title.main(["helper"]) == 2
    assert bluray_title.main(["helper", str(tmp_path)]) == 1
    assert "bd_open failed" in capsys.readouterr().err


class _NoTitles:
    """libbluray as it answers for a disc with no usable title."""

    def __init__(self, titles=1, main=0, info=None):
        self.titles, self.main, self.info = titles, main, info

    def bd_get_titles(self, bd, flags, min_length):
        return self.titles

    def bd_get_main_title(self, bd):
        return self.main

    def bd_get_title_info(self, bd, index, angle):
        return self.info

    def bd_select_playlist(self, bd, playlist):
        return 0


def test_a_disc_without_a_usable_title_has_none():
    from emuwarez_uploadrr.services import bluray_title
    assert bluray_title.main_title(_NoTitles(titles=0), None) is None
    assert bluray_title.main_title(_NoTitles(main=-1), None) is None
    assert bluray_title.main_title(_NoTitles(info=None), None) is None
    assert bluray_title.write_sample(_NoTitles(), None, 800, "unused", 1) == 0


def test_a_report_without_the_disc_s_title_is_not_kept(monkeypatch, tmp_path):
    iso = tmp_path / "Dune.2021.iso"
    iso.write_bytes(b"\0" * 4096)
    calls = []
    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: True)
    monkeypatch.setattr(disc_info, "mediainfo", lambda p: calls.append(p))
    monkeypatch.setattr(media_probe, "run_mediainfo_json", lambda p: {"media": {"track": [{"@type": "General"}]}})
    media_info_service.build_mediainfo_report(str(iso))
    media_info_service.build_mediainfo_report(str(iso))
    assert len(calls) == 2  # the second read asks libbluray again

"""A full Blu-ray: go-bdinfo's report, its failures and an ISO as a disc."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from src import discparse, videoprocessor
from src.discparse import DiscParse
from src.exceptions import BDInfoExtractionError
from src.mediainfo import MediaInfoHandler
from src.screenshots import generator as generator_module
from src.screenshots.generator import ScreenshotGenerator
from src.videoprocessor import VideoProcessor

# The shape of `bdinfo <disc> --main` (go-bdinfo's internal/report/report.go): the forums paste, then the quick summary.
REPORT = """\


********************
PLAYLIST: 00800.MPLS
********************


<--- BEGIN FORUMS PASTE --->
[code]
                                                                                                Total   Video
Title                                                           Codec   Length  Movie Size      Disc Size       Bitrate Bitrate Main Audio Track                          Secondary Audio Track
-----                                                           ------  ------- --------------  --------------  ------- ------- ------------------                        ---------------------
00800.MPLS                                                      AVC     1:52:15 29,555,400,192  45,123,456,789  35.10   29.99   DTS-HD Master 5.1 3462Kbps (48kHz/24-bit)
[/code]


[code]


DISC INFO:


Disc Title:     Prueba
Disc Label:     PRUEBA_BD
Disc Size:      45,123,456,789 bytes
Protection:     AACS
BDInfo:         0.4.2


PLAYLIST REPORT:


Name:                   00800.MPLS
Length:                 1:52:15.229 (h:m:s.ms)
Size:                   29,555,400,192 bytes
Total Bitrate:          35.10 Mbps


FILES:


Name            Time In         Length          Size            Total Bitrate
----            -------         ------          ----            -------------
00055.M2TS      0:00:00.000     1:52:15.229     29,555,400,192  35,102


CHAPTERS:


[/code]
<---- END FORUMS PASTE ---->


QUICK SUMMARY:


Disc Title: Prueba
Disc Label: PRUEBA_BD
Disc Size: 45,123,456,789 bytes
Protection: AACS
Playlist: 00800.MPLS
Size: 29,555,400,192 bytes
Length: 1:52:15.229
Total Bitrate: 35.10 Mbps
Video: MPEG-4 AVC Video / 29999 kbps / 1080p / 23.976 fps / 16:9 / High Profile 4.1
Audio: Spanish / DTS-HD Master Audio / 5.1 / 48 kHz / 3462 kbps / 24-bit (DTS Core: 5.1 / 48 kHz / 1509 kbps / 24-bit)
Audio: English / Dolby Digital Audio / 5.1 / 48 kHz / 640 kbps
Subtitle: Spanish / 30.123 kbps





"""


def run(coro):
    return asyncio.run(coro)


def test_the_go_bdinfo_report_is_read_like_bdinfo_s(tmp_path):
    parse = DiscParse()
    quick, ext, files = run(parse._extract_bdinfo_sections(_written(tmp_path, REPORT)))
    info = run(parse.parse_bdinfo(quick, files, Path("/d")))

    assert (info["playlist"], info["length"], info["title"]) == ("00800", "1:52:15", "Prueba")
    assert info["video"][0]["codec"] == "MPEG-4 AVC Video" and info["video"][0]["res"] == "1080p"
    assert [(a["language"], a["codec"], a["channels"]) for a in info["audio"]] == [
        ("Spanish", "DTS-HD Master Audio", "5.1"), ("English", "Dolby Digital Audio", "5.1")]
    assert info["subtitles"] == ["Spanish"]
    assert ext.lstrip().startswith("DISC INFO:")


def test_a_3d_avc_line_is_read_too(tmp_path):
    parse = DiscParse()
    report = REPORT.replace("29999 kbps / 1080p", "29999 kbps / Left Eye / 1080p")
    quick, _ext, files = run(parse._extract_bdinfo_sections(_written(tmp_path, report)))
    video = run(parse.parse_bdinfo(quick, files, Path("/d")))["video"][0]

    assert (video["3d"], video["res"], video["profile"], video["color"]) == ("Left Eye", "1080p", "High Profile 4.1", "")


def _written(folder: Path, text: str) -> Path:
    f = folder / "BDINFO.txt"
    f.write_text(text, encoding="utf-8")
    return f


class _Process:
    def __init__(self, code, output=b""):
        self.returncode, self._output = code, output

    async def communicate(self):
        return self._output, None


def test_without_go_bdinfo_the_error_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(discparse.shutil, "which", lambda _: None)
    with pytest.raises(BDInfoExtractionError, match="not installed"):
        run(DiscParse().run_bdinfo(tmp_path / "Peli.iso", tmp_path))


def test_bdinfo_runs_on_the_folder_that_holds_bdmv_and_on_the_main_playlist(monkeypatch, tmp_path):
    calls = []

    async def fake_exec(*args, **_kwargs):
        calls.append(args)
        Path(args[args.index("-o") + 1]).write_text(REPORT, encoding="utf-8")
        return _Process(0)

    monkeypatch.setattr(discparse.shutil, "which", lambda _: "/usr/local/bin/bdinfo")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    report = run(DiscParse().run_bdinfo(tmp_path / "Peli" / "BDMV", tmp_path))

    assert calls == [("/usr/local/bin/bdinfo", str(tmp_path / "Peli"), "--main", "-o", str(tmp_path / "BDINFO.txt"))]
    assert report.read_text(encoding="utf-8") == REPORT


def test_a_failed_bdinfo_says_why(monkeypatch, tmp_path):
    async def fake_exec(*_args, **_kwargs):
        return _Process(1, b"scanning\nerror: no BDMV folder found\n")

    monkeypatch.setattr(discparse.shutil, "which", lambda _: "/usr/local/bin/bdinfo")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    with pytest.raises(BDInfoExtractionError, match=r"Peli\.iso \(exit 1\): error: no BDMV folder found"):
        run(DiscParse().run_bdinfo(tmp_path / "Peli.iso", tmp_path))


def test_a_report_without_video_is_an_error(monkeypatch, tmp_path):
    async def report_without_video(self, _path, save_dir):
        return _written(save_dir, REPORT.replace("Video: MPEG-4 AVC Video / 29999 kbps / 1080p / 23.976 fps / 16:9 / High Profile 4.1\n", ""))

    monkeypatch.setattr(DiscParse, "_process_bdinfo", report_without_video)
    (tmp_path / "tmp" / "u").mkdir(parents=True)

    with pytest.raises(BDInfoExtractionError, match="no video"):
        run(DiscParse().get_bdinfo([{"path": str(tmp_path / "Peli.iso")}], "u", str(tmp_path), []))


def test_a_resumed_iso_keeps_its_disc_title(monkeypatch, tmp_path):
    async def report(self, _path, save_dir):
        return _written(save_dir, REPORT)

    monkeypatch.setattr(DiscParse, "_process_bdinfo", report)
    (tmp_path / "tmp" / "u").mkdir(parents=True)
    iso = str(tmp_path / "Peli.iso")  # no XML title: the summary file says "Title: Unknown"

    titles = [run(DiscParse().get_bdinfo([{"path": iso}], "u", str(tmp_path), []))[1]["title"] for _ in range(2)]

    assert titles == ["Prueba", "Prueba"]


def test_an_iso_is_a_blu_ray(monkeypatch, tmp_path):
    iso = tmp_path / "Peli 2020.iso"
    iso.write_bytes(b"\0" * 10)
    seen = []

    async def bdinfo(self, discs, uuid, base_dir, meta_discs):
        seen.append([dict(d) for d in discs])
        return discs, {"video": [{}]}

    monkeypatch.setattr(DiscParse, "get_bdinfo", bdinfo)
    processor = VideoProcessor.__new__(VideoProcessor)
    processor.base_dir = tmp_path

    is_disc, _, info, discs = run(processor._get_disc({"path": str(iso), "uuid": "u"}))

    assert is_disc == "BDMV" and info == {"video": [{}]}
    assert seen == [[{"path": str(iso), "name": "Peli 2020", "type": "BDMV", "summary": "", "bdinfo": "", "iso": True}]]


def test_a_blu_ray_folder_is_described_by_its_main_playlist(monkeypatch, tmp_path):
    clips = tmp_path / "Peli 2020" / "BDMV" / "CLIPINF"
    clips.mkdir(parents=True)
    (clips / "00100.clpi").write_bytes(b"\0" * 90)  # an extra with a longer clip than the film's

    async def not_scene(video, imdb):
        return video, False, imdb

    async def export_info(**_kwargs):
        raise AssertionError("no clip speaks for the disc")

    monkeypatch.setattr(videoprocessor, "is_scene", not_scene)
    monkeypatch.setattr(MediaInfoHandler, "_instance", None)
    handler = MediaInfoHandler({}, str(tmp_path))
    monkeypatch.setattr(handler, "exportInfo", export_info)
    processor = VideoProcessor({"DEFAULT": {}, "TRACKERS": {}}, handler, tmp_path)
    bdinfo = {"title": "Peli", "label": "PELI", "video": [{"res": "1080p"}],
              "audio": [{"language": "Spanish", "codec": "DTS-HD Master Audio", "channels": "5.1"},
                        {"language": "English", "codec": "Dolby Digital Audio", "channels": "2.0"}]}
    meta = {"manual_type": "disc", "manual_year": 2020, "is_disc": "BDMV", "path": str(clips.parents[1]), "uuid": "u",
            "category": "MOVIE", "discs": [{"bdinfo": bdinfo}], "bdinfo": bdinfo, "original_language": "en"}

    meta = run(processor._process_disc_type(meta, None))

    assert (meta["type"], meta["filename"], meta["resolution"]) == ("DISC", "Peli", "1080p")
    assert handler.get_audio("u", meta, bdinfo)[:3] == ("DUAL", "DD 2.0", "2.0")


def test_the_screenshots_of_a_blu_ray_folder_are_timed_in_seconds(monkeypatch, tmp_path):
    stream = tmp_path / "BDMV" / "STREAM"
    stream.mkdir(parents=True)
    (stream / "00001.m2ts").write_bytes(b"\0")
    (stream / "00800.m2ts").write_bytes(b"\0" * 9)
    video = SimpleNamespace(track_type="Video", duration=6735000)
    monkeypatch.setattr(generator_module.MediaInfo, "parse", lambda _path: SimpleNamespace(tracks=[video]))
    generator = ScreenshotGenerator.__new__(ScreenshotGenerator)

    assert generator.get_main_m2ts_and_duration({"path": str(tmp_path), "discs": [{}]}) == (str(stream / "00800.m2ts"), 6735.0)


def test_the_screenshots_of_an_iso_come_through_libbluray():
    generator = ScreenshotGenerator.__new__(ScreenshotGenerator)
    meta = {"path": "/u/Peli.iso", "discs": [{"path": "/u/Peli.iso", "iso": True}], "bdinfo": {"length": "1:52:15"}}

    assert generator.get_main_m2ts_and_duration(meta) == ("bluray:/u/Peli.iso", 6735.0)
    meta["bdinfo"]["length"] = "0:00:15"
    with pytest.raises(ValueError, match="too short"):
        generator.get_main_m2ts_and_duration(meta)


def test_the_hdr_of_an_iso_comes_from_bdinfo(tmp_path):
    mi = object.__new__(MediaInfoHandler)
    mi._cache, mi.base_dir = {}, tmp_path  # a Blu-ray never gets a MediaInfo.json
    bdinfo = {"video": [{"hdr_dv": "HDR10"}, {"hdr_dv": "Dolby Vision"}]}

    assert mi.get_hdr("u", bdinfo) == "DV HDR"
    assert mi.get_hdr("u") == ""


def test_without_mediainfo_the_audio_languages_of_an_iso_come_from_bdinfo(tmp_path):
    mi = object.__new__(MediaInfoHandler)
    mi._cache, mi.base_dir = {}, tmp_path
    bdinfo = {"audio": [{"language": "Spanish", "codec": "DTS-HD Master Audio", "channels": "7.1"},
                        {"language": "English", "codec": "Dolby Digital Audio", "channels": "5.1"}]}

    lang, _audio, chan, commentary, silent = mi.get_audio("u", {"original_language": "en", "year": "2020"}, bdinfo)

    assert (lang, chan, commentary, silent) == ("DUAL", "5.1", False, False)  # BDInfo's own notation


@pytest.mark.parametrize("original, audio", [
    ("ja", "LPCM 2.0"),        # BDInfo puts the dub with more channels first
    ("fr", "DTS-HD MA 5.1"),   # the disc has no original track
    (None, "DTS-HD MA 5.1"),
])
def test_a_blu_ray_is_named_by_its_original_audio(tmp_path, original, audio):
    mi = object.__new__(MediaInfoHandler)
    mi._cache, mi.base_dir = {}, tmp_path
    bdinfo = {"audio": [{"language": "English", "codec": "DTS-HD Master Audio", "channels": "5.1"},
                        {"language": "Japanese", "codec": "LPCM Audio", "channels": "2.0"}]}

    assert mi.get_audio("u", {"original_language": original, "year": "2020"}, bdinfo)[1] == audio


def test_a_cantonese_original_is_the_chinese_track(tmp_path):
    mi = object.__new__(MediaInfoHandler)
    mi._cache, mi.base_dir = {}, tmp_path
    bdinfo = {"audio": [{"language": "English", "codec": "DTS-HD Master Audio", "channels": "5.1"},
                        {"language": "Chinese", "codec": "LPCM Audio", "channels": "1.0"}]}
    meta = {"original_language": "cn", "year": "2020"}  # as TMDb writes it

    assert mi.get_audio("u", meta, bdinfo)[:2] == ("DUAL", "LPCM 1.0")
    assert mi.get_audio("u", meta, {"audio": bdinfo["audio"][1:]})[0] == "CHINESE"  # not DUBBED


@pytest.fixture
def dvd(tmp_path, monkeypatch):
    """A DVD with VOBs of the durations given, whose captures are written as (file, name, second) without ffmpeg."""
    from src.screenshots import generator

    def make(durations, main_set, unusable=lambda file, second: False):
        for name in durations:
            (tmp_path / name).touch()
        monkeypatch.setattr(generator.ffmpeg, "probe", lambda path: {"format": {"duration": durations[Path(path).name]}})
        gen = ScreenshotGenerator({"SCREENS": {}}, str(tmp_path))
        gen.tmp_dir, takes = tmp_path, []

        async def take(file, name, second, *args, **kwargs):
            takes.append((Path(file).name, name, second))
            return None if unusable(Path(file).name, second) else (name, second)

        monkeypatch.setattr(gen, "_take_screenshot", take)
        monkeypatch.setattr(gen, "_is_usable_capture", bool)
        monkeypatch.setattr(gen, "is_low_content", lambda path: False)
        monkeypatch.setattr(gen, "_next_index", lambda filename: len(takes))
        meta = {"discs": [{"path": str(tmp_path), "main_set": main_set}]}
        return (lambda n: asyncio.run(gen._generate_dvd(meta, "Amelie", n))), takes

    return make


def test_each_dvd_capture_gets_its_own_file_and_falls_inside_its_vob(dvd):
    durations = {"VTS_01_1.VOB": 600.0, "VTS_01_2.VOB": 600.0, "VTS_01_3.VOB": 90.0}
    generate, takes = dvd(durations, ["01_1.VOB", "01_2.VOB", "01_3.VOB"])

    assert len(generate(4)) == 4
    assert sorted(name for _, name, _ in takes) == [f"Amelie-{i}.png" for i in range(4)]
    assert {file for file, _, _ in takes} >= {"VTS_01_1.VOB", "VTS_01_2.VOB"}
    assert all(0 <= second <= durations[file] for file, _, second in takes)


def test_a_dvd_capture_is_retaken_in_the_vob_its_time_falls_in(dvd):
    # Every capture fails: the retries used to ask the first VOB for seconds that only the whole film has.
    durations = {"VTS_01_1.VOB": 600.0, "VTS_01_2.VOB": 600.0}
    generate, takes = dvd(durations, ["01_1.VOB", "01_2.VOB"], unusable=lambda file, second: True)

    generate(4)
    assert len(takes) == 8
    assert {file for file, _, _ in takes[4:]} == set(durations)
    assert all(0 <= second <= durations[file] for file, _, second in takes)


@pytest.mark.parametrize(("main_set", "expected"), [
    (["02_0.VOB", "02_1.VOB"], {"VTS_02_1.VOB"}),
    (["03_1.VOB"], {"VTS_01_1.VOB", "VTS_02_0.VOB", "VTS_02_1.VOB"}),  # under a minute: any other will do
    ([], {"VTS_01_1.VOB", "VTS_02_0.VOB", "VTS_02_1.VOB"}),
])
def test_dvd_captures_come_from_the_main_title_set(dvd, main_set, expected):
    generate, takes = dvd({"VTS_01_1.VOB": 600.0, "VTS_02_0.VOB": 600.0, "VTS_02_1.VOB": 600.0, "VTS_03_1.VOB": 5.0}, main_set)

    assert len(generate(6)) == 6
    assert {file for file, _, _ in takes} == expected

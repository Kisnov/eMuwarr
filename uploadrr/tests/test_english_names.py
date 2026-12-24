"""The names DarkPeers, OnlyEncodes+, InfinityHD and ReelFliX ask for (`naming.format` `english`): their order, `DD+`
and a language tag about the English dub (src/utils/english_names.py)."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from src.databases.tmdb import TMDbHandler
from src.trackers.unit3d_tabla import class_for
from src.utils.english_names import audio_languages, dub_tag

ENGLISH = ("DARK", "OE", "IHD", "RF")


def _mi(*languages, **titles):
    tracks = [{"@type": "Audio", "Language": x} for x in languages]
    tracks += [{"@type": "Audio", "Language": language, "Title": title} for language, title in titles.items()]
    return {"media": {"track": [{"@type": "General"}, {"@type": "Video"}, *tracks, {"@type": "Text", "Language": "fr"}]}}


def _meta(*audio, **extra):
    """meta the way videoprocessor leaves it: every slot of the templates, `lang` counting languages and DDP."""
    return {"category": "MOVIE", "type": "WEBDL", "title": "Movie", "aka": "", "year": "2024", "cut": "", "ratio": "",
            "edition": "", "repack": "", "resolution": "1080p", "region": "", "uhd": "", "source": "WEB", "hdr": "",
            "service": "NF", "video_codec": "AVC", "video_encode": "H.264", "audio": "DDP 5.1", "lang": "DUAL",
            "season": "", "episode": "", "episode_title": "", "part": "", "3D": "", "dvd_size": "", "is_disc": None,
            "tag": "-GRUPO", "original_title": "Movie", "original_language": "en", "tmdb_original_language": "en",
            "name": "Uploadrr's own", "mediainfo": _mi(*audio), **extra}


def _name(tracker, meta):
    return class_for(tracker)(config={}).edit_name(meta)


@pytest.mark.parametrize("original, audio, dark, oe, ihd", [
    ("en", ["en"], "", "", ""),
    ("en", ["en", "es"], "Spanish MULTi", "", "Multi"),
    ("en", ["es", "en", "sv"], "MULTi", "", "Multi"),
    ("en", ["en", "sv"], "Swedish MULTi", "", "Multi"),
    ("ja", ["ja"], "", "", ""),
    ("ja", ["ja", "en"], "Dual-Audio", "Dual-Audio", "Dual-Audio"),
    ("ja", ["en"], "Dubbed", "Dubbed", "Dubbed"),
    ("ja", ["sv"], "Swedish Dubbed", "", ""),
    ("ja", ["ja", "de"], "German MULTi", "", "Multi"),
    ("ja", ["en", "de"], "German MULTi", "", "Multi"),
    ("ja", ["es", "ja", "en"], "MULTi", "Dual-Audio", "Multi"),
    ("ja", ["es", "ja", "de"], "MULTi", "", "Multi"),
    ("es", ["es"], "", "", ""),
    ("", ["es", "en"], "", "", ""),  # not known: no tag rather than a wrong one
    ("ja", [], "", "", ""),
])
def test_the_language_tag_of_each_guide(original, audio, dark, oe, ihd):
    assert (dub_tag(original, audio, "matrix"), dub_tag(original, audio, "english"), dub_tag(original, audio, "multi")) == (
        dark, oe, ihd)


def test_the_audio_languages_leave_out_what_is_not_dialogue_and_join_variants():
    meta = {"mediainfo": _mi("es-419", "es-ES", "nb", "no", "yue", "cmn", "zxx", fr="Director's commentary",
                             de="Isolated score")}
    assert audio_languages(meta) == ["es", "no", "zh"]


@pytest.mark.parametrize("unsaid", ["und", "", "mis", "qaa"])
def test_a_track_that_does_not_say_its_language_leaves_the_name_without_tags(unsaid):
    """It is probably the original: `Dubbed` or SPANISH would be a guess."""
    for tracker in ENGLISH:
        assert _name(tracker, _meta(unsaid, "en", tmdb_original_language="ja")) == "Movie 2024 1080p NF WEB-DL DD+ 5.1 H.264-GRUPO"
        assert _name(tracker, _meta(unsaid, "es")) == "Movie 2024 1080p NF WEB-DL DD+ 5.1 H.264-GRUPO"


def test_a_videos_tracks_come_from_the_runs_mediainfo_file(tmp_path):
    """videoprocessor sets meta["mediainfo"] to None and leaves the tracks in the run's folder."""
    folder = tmp_path / "tmp" / "Peli"
    folder.mkdir(parents=True)
    (folder / "MediaInfo.json").write_text(json.dumps(_mi("ja", "en")), encoding="utf-8")
    meta = _meta(mediainfo=None, base_dir=str(tmp_path), uuid="Peli", tmdb_original_language="ja")
    assert _name("RF", meta) == "Movie 2024 1080p NF WEB-DL Dual-Audio DD+ 5.1 H.264-GRUPO"
    meta["name"] = "Movie 2024 1080p WEB-DL-GRUPO"
    (folder / "MediaInfo.json").write_text(json.dumps(_mi("en", "es-ES")), encoding="utf-8")
    assert _name("LT", meta) == "Movie 2024 1080p WEB-DL [CAST]-GRUPO"
    (folder / "MediaInfo.json").write_text("{", encoding="utf-8")
    assert _name("RF", meta) == "Movie 2024 1080p NF WEB-DL DD+ 5.1 H.264-GRUPO"


def test_only_onlyencodes_writes_the_language_without_english_audio():
    pack = _meta("ja", category="TV", season="S01", episode="E02", tmdb_original_language="ja", aka="AKA Eiga",
                 series_name_shared=False)
    assert _name("OE", pack) == "Movie AKA Eiga S01E02 JAPANESE 1080p NF WEB-DL DD+ 5.1 H.264-GRUPO"
    assert _name("DARK", pack) == _name("IHD", pack) == "Movie AKA Eiga S01E02 1080p NF WEB-DL DD+ 5.1 H.264-GRUPO"
    assert _name("OE", _meta("es", tmdb_original_language="es")) == "Movie 2024 SPANISH 1080p NF WEB-DL DD+ 5.1 H.264-GRUPO"
    assert "JAPANESE" not in _name("OE", _meta("ja", "en", tmdb_original_language="ja"))
    # An ISO has no MediaInfo: BDInfo names its languages.
    disc = _meta(type="DISC", is_disc="BDMV", source="Blu-ray", mediainfo=None, tmdb_original_language="ja",
                 bdinfo={"audio": [{"language": "French"}, {"language": "Japanese"}]})
    assert _name("OE", disc) == "Movie 2024 JAPANESE 1080p Blu-ray AVC DD+ 5.1-GRUPO"
    disc["bdinfo"]["audio"].append({"language": "English"})
    assert _name("OE", disc) == "Movie 2024 1080p Blu-ray AVC DD+ 5.1-GRUPO"


@pytest.mark.parametrize("tracker", ENGLISH)
def test_the_order_of_the_guides(tracker):
    encode = _meta("en", type="ENCODE", source="BluRay", uhd="UHD", hdr="DV HDR", video_encode="x265", aka="AKA Otra",
                   audio="DDP 7.1 Atmos", cut="Extended", edition="Hybrid Remastered", repack="REPACK")
    assert _name(tracker, encode) == ("Movie AKA Otra 2024 Extended Hybrid REPACK 1080p Remastered UHD BluRay "
                                      "DD+ 7.1 Atmos DV HDR x265-GRUPO")
    spanish = _meta("en", "es", title="The Title", aka="AKA El Titulo", original_title="El Titulo", audio="DTS-HD MA 5.1",
                    original_language="es", tmdb_original_language="es", type="REMUX", source="BluRay")
    assert _name(tracker, spanish) == ("The Title AKA El Titulo 2024 1080p BluRay REMUX AVC Dual-Audio DTS-HD MA 5.1-GRUPO")
    # No language tag on a disc.
    disc = _meta("ja", "en", type="DISC", is_disc="BDMV", source="Blu-ray", tmdb_original_language="ja")
    assert _name(tracker, disc) == "Movie 2024 1080p Blu-ray AVC DD+ 5.1-GRUPO"


@pytest.mark.parametrize("slots, expected", [
    ({"type": "DISC", "is_disc": "DVD", "source": "PAL DVD", "dvd_size": "DVD9"}, "PAL DVD DVD9 DD+ 5.1"),
    ({"type": "DISC", "is_disc": "HDDVD", "source": "HD DVD"}, "1080p HD DVD AVC DD+ 5.1"),
    ({"type": "REMUX", "source": "PAL DVD"}, "PAL DVD REMUX Dual-Audio DD+ 5.1"),
    ({"type": "REMUX", "source": "BluRay", "hdr": "HDR"}, "1080p BluRay REMUX HDR AVC Dual-Audio DD+ 5.1"),
    ({"type": "HDTV", "source": "HDTV", "hdr": "HLG"}, "1080p HDTV Dual-Audio DD+ 5.1 HLG H.264"),
    ({"type": "WEBRIP"}, "1080p NF WEBRip Dual-Audio DD+ 5.1 H.264"),
    ({"type": "SD", "source": "DVDRip", "resolution": "480p"}, "480p DVDRip Dual-Audio DD+ 5.1 H.264"),
])
def test_every_kind_of_upload(slots, expected):
    """A series' disc too says its season, and its year when another has its name."""
    meta = _meta("ja", "en", tmdb_original_language="ja", **slots)
    assert _name("DARK", meta) == f"Movie 2024 {expected}-GRUPO"
    meta.update(category="TV", season="S01", series_name_shared=True)
    assert _name("DARK", meta) == f"Movie 2024 S01 {expected}-GRUPO"
    assert _name("DARK", {**meta, "series_name_shared": False}) == f"Movie S01 {expected}-GRUPO"


def test_another_series_answer_does_not_take_the_year_out():
    """A resume with a corrected TMDb id, when TMDb doesn't answer for the new one."""
    meta = _meta("en", category="TV", season="S01", series_name_shared=False, series_name_shared_id=7)
    assert _name("DARK", {**meta, "tmdb": 7}).startswith("Movie S01 ")
    assert _name("DARK", {**meta, "tmdb": "7"}).startswith("Movie S01 ")
    assert _name("DARK", {**meta, "tmdb": 8}).startswith("Movie 2024 S01 ")


def test_no_group_no_dub_no_aka_and_the_length():
    meta = _meta("en", tmdb_original_language="ja", aka="AKA Eiga", no_tag=True, no_dub=True, no_aka=True)
    assert _name("DARK", meta) == "Movie 2024 1080p NF WEB-DL DD+ 5.1 H.264"
    assert "Dual-Audio" in _name("DARK", {**meta, "mediainfo": _mi("ja", "en")})  # -nodub only takes "Dubbed" off
    assert len(_name("DARK", _meta("en", title="A" * 300))) == 255
    long = _name("DARK", _meta("en", title="A" * 150, aka="AKA " + "B" * 150))
    assert "BBB" not in long and long.endswith("-GRUPO")


def test_uploadrrs_own_name_when_meta_lacks_a_slot():
    meta = _meta("en")
    del meta["service"]
    assert _name("DARK", meta) == "Uploadrr's own"


@pytest.mark.parametrize("shared, year", [(True, "2024 "), (False, ""), (None, "2024 ")])
def test_a_series_carries_the_year_only_when_another_has_its_name(shared, year):
    meta = _meta("en", category="TV", season="S01", series_name_shared=shared)
    assert _name("DARK", meta) == f"Movie {year}S01 1080p NF WEB-DL DD+ 5.1 H.264-GRUPO"


@pytest.mark.parametrize("results, shared", [
    ([{"id": 7, "name": "The Office"}, {"id": 8, "name": "the office"}], True),
    ([{"id": 7, "name": "The Office"}, {"id": 9, "name": "The Office Mashup"}], False),
    (None, None),
    ("many", None),  # a namesake may be on another page
])
def test_tmdb_says_whether_another_series_has_the_name(results, shared):
    tmdb = TMDbHandler({"DEFAULT": {"tmdb": "x"}})
    asked = []

    async def get(endpoint, params):
        asked.append((endpoint, params["query"]))
        if results is None:
            raise httpx.ReadTimeout("cut")
        found = {"results": [], "total_pages": 3} if results == "many" else {"results": results, "total_pages": 1}
        return httpx.Response(200, json=found, request=httpx.Request("GET", "https://tmdb.example"))

    async def no_wait():
        return None

    tmdb.client.get, tmdb.rate_limit = get, no_wait
    assert asyncio.run(tmdb._series_name_shared({"id": 7, "name": "The Office"})) is shared
    assert asked == [("/search/tv", "The Office")]


def test_a_resumed_run_does_not_ask_again_unless_it_is_another_series(monkeypatch):
    tmdb = TMDbHandler({"DEFAULT": {"tmdb": "x"}})
    asked = []

    async def get(endpoint, params):
        asked.append(endpoint)
        series = {"id": 7, "name": "The Office", "adult": False, "overview": "", "first_air_date": "2005-03-24"}
        return httpx.Response(200, json={"results": []} if "search" in endpoint else series,
                              request=httpx.Request("GET", "https://tmdb.example"))

    async def no_wait():
        return None

    async def no_aka(*_a):
        return "", "en"

    async def no_trailer(*_a):
        return {}

    monkeypatch.setattr("src.databases.imdb.IMDbHandler.find_aka", no_aka)
    tmdb.client.get, tmdb.rate_limit, tmdb._trailer_en_idioma_original = get, no_wait, no_trailer
    meta = {"category": "TV", "tmdb": "7", "anime": True, "title": "The Office"}
    meta = asyncio.run(tmdb._fetch_tmdb_metadata(meta))
    assert meta["series_name_shared"] is False and asked == ["/tv/7", "/search/tv"]
    meta = asyncio.run(tmdb._fetch_tmdb_metadata(json.loads(json.dumps(meta))))
    assert asked == ["/tv/7", "/search/tv", "/tv/7"]
    asyncio.run(tmdb._fetch_tmdb_metadata({**meta, "tmdb": "8"}))
    assert asked[-2:] == ["/tv/8", "/search/tv"]

"""ReelFliX (RF) and InfinityHD (IHD): two English-speaking UNIT3D trackers, named by Uploadrr (no `-mt`)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.services import trackers
from emuwarez_uploadrr.services.tracker_rules import rules_for, rules_for_upload
from emuwarez_uploadrr.services.uploadrr_contract import build_uploadrr_emu_command

UPLOADRR = Path(__file__).resolve().parents[1] / "uploadrr"


def _movie(**extra):
    return {"item_type": "movie", "audio_languages": "eng", "original_language": "English", "resolution": "1080p",
            **extra}


@pytest.fixture
def conn(isolated_db):
    with connect(str(isolated_db / "e.db")) as c:
        init_db(c)
        yield c


def _table(name):
    return json.loads((UPLOADRR / "data" / "trackers" / f"{name}.json").read_text(encoding="utf-8"))


def _tokens(table, section):
    return {t: e["id"] for e in table[section] for t in e["tokens"]}


def test_the_rows():
    rf, ihd = trackers.obtener("rf"), trackers.obtener("ihd")
    assert (rf.uploadrr, rf.url, rf.movies_only, rf.min_resolution) == ("RF", "https://reelflix.cc", True, 0)
    assert (ihd.uploadrr, ihd.url, ihd.movies_only, ihd.min_resolution) == ("IHD", "https://infinityhd.net", False, 1080)
    for t in (rf, ihd):
        assert t.language_rules == trackers.ENGLISH_RULES and t.naming == trackers.NAMING_UPLOADRR
        assert trackers.nombre_de(t.uploadrr) == t.nombre


@pytest.mark.parametrize("tracker", ["rf", "ihd"])
def test_the_english_rule_applies(tracker):
    assert rules_for(tracker, _movie(audio_languages="spa / eng")).permitido
    assert rules_for(tracker, _movie(original_language="Japanese", audio_languages="jpn",
                                     subtitle_languages="eng")).permitido
    # Without English subtitles a Japanese film is refused on InfinityHD and only trumpable on ReelFliX.
    reglas = rules_for(tracker, _movie(original_language="Japanese", audio_languages="jpn"))
    assert reglas.permitido is (tracker == "rf")


@pytest.mark.parametrize("tracker, tk", [("rf", "RF"), ("ihd", "IHD")])
def test_the_argv_has_the_tracker_and_no_mt(tracker, tk):
    # The callers pass the name only when the tracker's naming is eMuwarez's (upload_preflight, consultas)
    assert trackers.obtener(tracker).naming == trackers.NAMING_UPLOADRR
    argv = build_uploadrr_emu_command(
        python_path="python3", uploadrr_script_path="/opt/Uploadrr/upload.py", prepared_path="/data/Film.2024.mkv",
        torrent_name=None, tmdb_id="603", category="movie", resolution="1080p", release_format="WEB-DL",
        tracker=tk)
    assert argv[argv.index("-tk") + 1] == tk
    assert "-mt" not in argv


@pytest.mark.parametrize("item_type", ["season", "episode"])
def test_reelflix_takes_no_series(conn, item_type):
    reglas = rules_for_upload(conn, _movie(item_type=item_type), "rf")
    assert (reglas.permitido, reglas.motivo) == (False, "ReelFliX solo admite películas.")
    assert rules_for_upload(conn, _movie(), "rf").permitido


def test_infinityhd_refuses_720p_and_takes_1080i(conn):
    refused = rules_for_upload(conn, _movie(resolution="720p"), "ihd")
    assert (refused.permitido, refused.motivo) == (
        False, "InfinityHD solo admite 1080p o más, y esta copia es 720p.")
    assert rules_for_upload(conn, _movie(resolution="1080i"), "ihd").permitido
    assert rules_for_upload(conn, _movie(resolution="2160p"), "ihd").permitido


def test_infinityhd_takes_series(conn):
    assert rules_for_upload(conn, _movie(item_type="episode"), "ihd").permitido


def test_the_anime_variant_reaches_infinityhds_anime_ids():
    cats = _tokens(_table("IHD"), "categories")
    assert (cats["movie"], cats["tv"], cats["movie_anime"], cats["tv_anime"]) == (1, 2, 4, 3)
    # Unit3dConTabla.get_cat_id looks up `<CATEGORY>_<VARIANT>` in this table: both anime tokens exist
    assert {"movie_anime", "tv_anime"} <= cats.keys()
    assert rules_for("ihd", _movie(audio_languages="eng / jpn"), anime=True).variante == "anime"


def test_the_id_tables():
    rf, ihd = _table("RF"), _table("IHD")
    assert _tokens(rf, "categories") == {"movie": 1}
    assert _tokens(rf, "types") == {"disc": 43, "remux": 40, "encode": 41, "webdl": 42, "web-dl": 42, "webrip": 45,
                                    "hdtv": 35}
    assert _tokens(rf, "resolutions")["540p"] == 11 and _tokens(rf, "resolutions")["1440p"] == 3
    assert _tokens(ihd, "types") == {"disc": 1, "remux": 2, "encode": 3, "webdl": 4, "web-dl": 4, "webrip": 5, "hdtv": 6}
    assert set(_tokens(ihd, "resolutions")) == {"4320p", "2160p", "1080p", "1440p", "1080i", "other"}
    assert rf["search"]["category_groups"]["movie"] == [1] and ihd["search"]["category_groups"]["tv"] == [2, 3]

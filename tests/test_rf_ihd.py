"""ReelFliX (RF) and InfinityHD (IHD): two English-speaking UNIT3D trackers, named by Uploadrr (no `-mt`)."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.services import trackers
from emuwarez_uploadrr.services.reglas_tracker import reglas_de, reglas_para_subir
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
    assert reglas_de(tracker, _movie(audio_languages="spa / eng")).permitido
    assert not reglas_de(tracker, _movie(original_language="Japanese", audio_languages="jpn")).permitido
    assert not reglas_de(tracker, _movie(original_language=None)).permitido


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
    reglas = reglas_para_subir(conn, _movie(item_type=item_type), "rf")
    assert (reglas.permitido, reglas.motivo) == (False, "ReelFliX solo admite películas.")
    assert reglas_para_subir(conn, _movie(), "rf").permitido


def test_infinityhd_refuses_720p_and_takes_1080i(conn):
    refused = reglas_para_subir(conn, _movie(resolution="720p"), "ihd")
    assert (refused.permitido, refused.motivo) == (
        False, "InfinityHD solo admite 1080p o más, y esta copia es 720p.")
    assert reglas_para_subir(conn, _movie(resolution="1080i"), "ihd").permitido
    assert reglas_para_subir(conn, _movie(resolution="2160p"), "ihd").permitido


def test_infinityhd_takes_series(conn):
    assert reglas_para_subir(conn, _movie(item_type="episode"), "ihd").permitido


def test_the_anime_variant_reaches_infinityhds_anime_ids():
    cats = _tokens(_table("IHD"), "categories")
    assert (cats["movie"], cats["tv"], cats["movie_anime"], cats["tv_anime"]) == (1, 2, 4, 3)
    # Unit3dConTabla.get_cat_id looks up `<CATEGORY>_<VARIANT>` in this table: both anime tokens exist
    assert {"movie_anime", "tv_anime"} <= cats.keys()
    assert reglas_de("ihd", _movie(audio_languages="eng / jpn"), anime=True).variante == "anime"


def test_the_id_tables():
    rf, ihd = _table("RF"), _table("IHD")
    assert _tokens(rf, "categories") == {"movie": 1}
    assert _tokens(rf, "types") == {"disc": 43, "remux": 40, "encode": 41, "webdl": 42, "web-dl": 42, "webrip": 45,
                                    "hdtv": 35}
    assert _tokens(rf, "resolutions")["540p"] == 11 and _tokens(rf, "resolutions")["1440p"] == 3
    assert _tokens(ihd, "types") == {"disc": 1, "remux": 2, "encode": 3, "webdl": 4, "web-dl": 4, "webrip": 5, "hdtv": 6}
    assert set(_tokens(ihd, "resolutions")) == {"4320p", "2160p", "1080p", "1440p", "1080i", "other"}
    assert rf["search"]["category_groups"]["movie"] == [1] and ihd["search"]["category_groups"]["tv"] == [2, 3]


def test_the_classes_follow_the_table_and_ask_nothing():
    for name in ("RF", "IHD"):
        source = (UPLOADRR / "src" / "trackers" / f"{name}.py").read_text(encoding="utf-8")
        assert "class %s(Unit3dConTabla)" % name in source
        assert "get_type_id" not in source and "get_cat_id" not in source
        assert not re.search(r"console\.print|Confirm\.ask|input\(", source)


def test_the_logos_are_there():
    logos = Path(__file__).resolve().parents[1] / "frontend" / "src" / "assets" / "trackers"
    assert (logos / "rf.png").is_file() and (logos / "ihd.png").is_file()

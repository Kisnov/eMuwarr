"""The English-speaking trackers' language rule (services/tracker_rules.py, `ENGLISH_RULES`, with each tracker's
`english_subtitles`, `original_audio` and `accepts_nordic`) and the original language it reads, which the library sync
takes from Radarr/Sonarr."""
from __future__ import annotations

import dataclasses

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.integrations import radarr, sonarr
from emuwarez_uploadrr.services import trackers
from emuwarez_uploadrr.services.library.sync import upsert_library_item
from emuwarez_uploadrr.services.tracker_rules import rules_for
from emuwarez_uploadrr.services.season_pack import variante_del_pack

ENG = dataclasses.replace(trackers.NOBS, id="eng", nombre="Inglés", prefijo_ajustes="eng", uploadrr="ENG",
                          language_rules=trackers.ENGLISH_RULES)


@pytest.fixture(autouse=True)
def _english_tracker(monkeypatch):
    monkeypatch.setitem(trackers.TRACKERS, ENG.id, ENG)


def _item(audio, original="English", subs=None):
    return {"audio_languages": audio, "subtitle_languages": subs, "original_language": original}


@pytest.mark.parametrize("audio", ["eng", "spa / eng", "eng / fre / ger"])
def test_english_audio_passes_castilian_or_not(audio):
    assert rules_for("eng", _item(audio)) == (True, "Audio en inglés.", None)


def test_anime_keeps_its_variant():
    assert rules_for("eng", _item("eng / jpn"), anime=True).variante == "anime"


@pytest.mark.parametrize("item", [
    _item("eng", original="Japanese"),            # an English dub of an anime (Magic Kaito, 2026-12-23)
    _item("jpn", original="Japanese", subs="eng"),
    _item("eng", original=None),                  # with English audio the original language doesn't matter
    _item("spa / jpn", original="Japanese", subs="spa / eng"),
])
def test_none_of_them_asks_for_an_english_original(item):
    assert rules_for("eng", item).permitido


@pytest.mark.parametrize("item, motivo", [
    (_item("jpn", original="Japanese"), "pide audio o subtítulos en inglés"),
    (_item("spa", original="French", subs="spa"), "ni el audio (spa) ni los subtítulos (spa)"),
])
def test_without_english_audio_or_subtitles_it_is_blocked(item, motivo):
    reglas = rules_for("eng", item)
    assert not reglas.permitido and motivo in reglas.motivo and reglas.motivo.startswith("Inglés")


def test_a_missing_original_audio_is_only_a_notice_by_default():
    reglas = rules_for("eng", _item("eng", original="Japanese"))
    assert reglas.permitido and "recomienda el audio original (JPN)" in reglas.motivo
    assert rules_for("eng", _item("eng / jpn", original="Japanese")).motivo == "Audio en inglés."
    assert rules_for("eng", _item("eng", original=None)).motivo == "Audio en inglés."  # nothing to recommend


def _with(monkeypatch, **changes):
    monkeypatch.setitem(trackers.TRACKERS, ENG.id, dataclasses.replace(ENG, **changes))


def test_original_audio_required_only_without_english_audio(monkeypatch):
    """DarkPeers: English (or Nordic) audio, or else the original audio with English (or Nordic) subtitles."""
    _with(monkeypatch, original_audio="required", accepts_nordic=True)
    assert rules_for("eng", _item("eng", original="Japanese")).permitido
    assert rules_for("eng", _item("swe", original="Japanese")).permitido
    assert rules_for("eng", _item("jpn", original="Japanese", subs="swe")).motivo == (
        "Subtítulos en inglés o nórdico, sin audio en inglés o nórdico (jpn).")
    reglas = rules_for("eng", _item("spa", original="Japanese", subs="eng"))
    assert not reglas.permitido and "el audio original (JPN)" in reglas.motivo
    assert "no se sabe el idioma original" in rules_for("eng", _item("spa", original=None, subs="eng")).motivo
    # A Spanish original counts with either Spanish.
    assert rules_for("eng", _item("lat", original="Spanish", subs="eng")).permitido


def test_nordic_counts_only_where_the_file_says_so(monkeypatch):
    assert not rules_for("eng", _item("swe", original="Swedish")).permitido
    _with(monkeypatch, accepts_nordic=True)
    assert rules_for("eng", _item("swe", original="Swedish")).permitido


def test_english_subtitles_required_on_what_is_not_english(monkeypatch):
    """InfinityHD: English subtitles must come with anything not in English, even with an English dub."""
    _with(monkeypatch, english_subtitles="required")
    assert rules_for("eng", _item("eng")).permitido
    assert rules_for("eng", _item("jpn", original="Japanese", subs="eng")).permitido
    reglas = rules_for("eng", _item("eng / jpn", original="Japanese"))
    assert not reglas.permitido and "el original es JPN" in reglas.motivo
    assert "no se sabe el idioma original" in rules_for("eng", _item("eng", original=None)).motivo


def test_advisory_subtitles_never_block(monkeypatch):
    """ReelFliX: a foreign film without English subtitles can only be trumped."""
    _with(monkeypatch, english_subtitles="advisory", original_audio="none")
    reglas = rules_for("eng", _item("jpn", original="Japanese"))
    assert reglas.permitido and "se puede sustituir" in reglas.motivo
    # An English dub doesn't replace the subtitles.
    assert "se puede sustituir" in rules_for("eng", _item("eng / jpn", original="Japanese")).motivo
    assert rules_for("eng", _item("jpn", original="Japanese", subs="eng")).motivo == (
        "Subtítulos en inglés, sin audio en inglés (jpn).")
    assert rules_for("eng", _item("spa", original="English")) == (
        True, "Sin audio ni subtítulos en inglés, y Inglés no lo prohíbe.", None)


def test_no_dialogue_needs_nothing_english():
    assert rules_for("eng", _item("zxx", original="French")).permitido
    assert rules_for("nobs", _item("zxx", original="French")).permitido


def test_the_bundled_files_say_each_trackers_rule():
    dark, oe, ihd, rf = (trackers.obtener(x) for x in ("dark", "oe", "ihd", "rf"))
    assert (dark.accepts_nordic, dark.english_subtitles, dark.original_audio) == (True, "or_audio", "required")
    assert (oe.accepts_nordic, oe.english_subtitles, oe.original_audio) == (False, "or_audio", "advisory")
    assert (ihd.english_subtitles, ihd.original_audio) == ("required", "advisory")
    assert (rf.english_subtitles, rf.original_audio) == ("advisory", "none")


def test_castilian_audio_is_no_trump_on_an_english_tracker():
    from emuwarez_uploadrr.services.emu_catalog import conclusion_duplicados
    hay = [{"veredicto": "igual", "aporta_audio": True}]
    assert conclusion_duplicados(hay, trackers.NOBS)["nivel"] == "trump"
    assert conclusion_duplicados(hay, ENG)["nivel"] != "trump"


def test_the_spanish_trackers_ignore_the_original_language():
    assert rules_for("nobs", _item("spa", original="Japanese")).permitido
    assert not rules_for("emu", _item("eng")).permitido


def test_a_pack_variant_reads_the_series_original_language():
    capitulos = [{"episode": _item("eng / jpn")}, {"episode": _item("eng")}]
    assert variante_del_pack(capitulos, "eng", anime=True) == "anime"


def test_radarr_and_sonarr_give_the_original_language():
    movie = {"id": 1, "title": "Heat", "year": 1995, "originalLanguage": {"id": 1, "name": "English"}}
    assert radarr.movie_to_library_item(movie, instance_id=1, instance_name="R").original_language == "English"
    assert radarr.movie_to_library_item({"id": 2, "title": "X"}, instance_id=1,
                                        instance_name="R").original_language is None
    series = {"id": 3, "title": "Dark", "originalLanguage": {"id": 4, "name": "German"}}
    assert sonarr.series_to_library_item(series, instance_id=2, instance_name="S").original_language == "German"


def test_the_sync_stores_it_and_a_resync_updates_it(isolated_db):
    with connect(str(isolated_db / "e.db")) as conn:
        init_db(conn)
        movie = {"id": 1, "title": "Heat", "year": 1995, "tmdbId": 949, "originalLanguage": {"name": "English"}}
        item_id = upsert_library_item(conn, radarr.movie_to_library_item(movie, instance_id=1, instance_name="R"))
        movie["originalLanguage"] = {"name": "French"}
        upsert_library_item(conn, radarr.movie_to_library_item(movie, instance_id=1, instance_name="R"))
        fila = conn.execute("SELECT original_language FROM library_items WHERE id = ?", (item_id,)).fetchone()
    assert fila[0] == "French"

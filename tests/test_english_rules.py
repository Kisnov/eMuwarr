"""The English-speaking trackers' language rule (services/reglas_tracker.py, `ENGLISH_RULES`) and the original
language it reads, which the library sync takes from Radarr/Sonarr."""
from __future__ import annotations

import dataclasses

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.integrations import radarr, sonarr
from emuwarez_uploadrr.services import trackers
from emuwarez_uploadrr.services.library.sync import upsert_library_item
from emuwarez_uploadrr.services.reglas_tracker import reglas_de
from emuwarez_uploadrr.services.season_pack import variante_del_pack

ENG = dataclasses.replace(trackers.NOBS, id="eng", nombre="Inglés", prefijo_ajustes="eng", uploadrr="ENG",
                          language_rules=trackers.ENGLISH_RULES)


@pytest.fixture(autouse=True)
def _english_tracker(monkeypatch):
    monkeypatch.setitem(trackers.TRACKERS, ENG.id, ENG)


def _item(audio, original="English", subs=None):
    return {"audio_languages": audio, "subtitle_languages": subs, "original_language": original}


@pytest.mark.parametrize("audio", ["eng", "spa / eng", "eng / fre / ger"])
def test_english_original_with_its_audio_passes_castilian_or_not(audio):
    assert reglas_de("eng", _item(audio)) == (True, "Audio original en inglés.", None)


def test_anime_keeps_its_variant():
    assert reglas_de("eng", _item("eng / jpn"), anime=True).variante == "anime"


@pytest.mark.parametrize("item, motivo", [
    (_item("jpn / eng", original="Japanese"), "el idioma original es Japanese"),
    (_item("spa", subs="eng"), "el audio (spa) no lo lleva"),
    (_item("eng", original=None), "no se sabe el idioma original"),
    (_item("eng", original="Unknown"), "no se sabe el idioma original"),
])
def test_blocked(item, motivo):
    reglas = reglas_de("eng", item)
    assert not reglas.permitido and motivo in reglas.motivo and reglas.motivo.startswith("Inglés")


def test_no_dialogue_still_needs_an_english_original():
    assert reglas_de("eng", _item("zxx")).permitido
    assert not reglas_de("eng", _item("zxx", original="French")).permitido
    assert reglas_de("nobs", _item("zxx", original="French")).permitido


def test_castilian_audio_is_no_trump_on_an_english_tracker():
    from emuwarez_uploadrr.services.emu_catalog import conclusion_duplicados
    hay = [{"veredicto": "igual", "aporta_audio": True}]
    assert conclusion_duplicados(hay, trackers.NOBS)["nivel"] == "trump"
    assert conclusion_duplicados(hay, ENG)["nivel"] != "trump"


def test_the_spanish_trackers_ignore_the_original_language():
    assert reglas_de("nobs", _item("spa", original="Japanese")).permitido
    assert not reglas_de("emu", _item("eng")).permitido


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

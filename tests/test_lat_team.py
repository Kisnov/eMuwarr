"""Lat-Team: the `latin` language rules, its naming (no -mt) and the Castilian trump that does not apply to it."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.services import trackers
from emuwarez_uploadrr.services.emu_catalog import conclusion_duplicados
from emuwarez_uploadrr.services.reglas_tracker import reglas_de


def _item(audio, subs=None, original="English"):
    return {"audio_languages": audio, "subtitle_languages": subs, "original_language": original}


def test_the_row():
    lt = trackers.obtener("lt")
    assert (lt.uploadrr, lt.language_rules, lt.naming) == ("LT", trackers.LATIN_RULES, trackers.NAMING_UPLOADRR)


@pytest.mark.parametrize("audio", ["eng / lat", "eng / lat / spa"])
def test_a_latino_dub_passes(audio):
    assert reglas_de("lt", _item(audio)) == (True, "Audio original y doblaje latino.", None)


def test_spanish_subtitles_go_with_subs():
    reglas = reglas_de("lt", _item("eng", subs="spa"))
    assert reglas.permitido and "[SUBS]" in reglas.motivo
    assert reglas_de("lt", _item("eng", subs="lat")).permitido


def test_a_castilian_dub_passes_with_a_cast_warning():
    reglas = reglas_de("lt", _item("eng / spa"))
    assert reglas.permitido and "[CAST]" in reglas.motivo and "no existe el doblaje latino" in reglas.motivo


def test_a_castilian_dub_is_cast_even_with_spanish_subtitles():
    assert "[CAST]" in reglas_de("lt", _item("eng / spa", subs="spa")).motivo


def test_a_spanish_original_needs_its_spanish_audio():
    assert not reglas_de("lt", _item("eng", original="Spanish")).permitido


def test_a_banned_group_is_refused(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.reglas_tracker import reglas_para_subir
    with connect(str(isolated_db / "e.db")) as conn:
        init_db(conn)
        item = {**_item("eng / es-419"), "release_group": "evo", "item_type": "movie"}
        reglas = reglas_para_subir(conn, item, "lt")
        assert reglas == (False, "Lat-Team no admite releases del grupo evo.", None)
        assert reglas_para_subir(conn, item, "nobs").motivo != reglas.motivo


@pytest.mark.parametrize("original, audio", [("Spanish", "spa"), ("Spanish", "es-419 / eng")])
def test_a_spanish_original_passes_on_its_own(original, audio):
    assert reglas_de("lt", _item(audio, original=original)) == (True, "Producción en español.", None)


def test_the_original_audio_is_required():
    reglas = reglas_de("lt", _item("lat", original="Japanese"))
    assert not reglas.permitido and "Lat-Team pide el audio original (Japanese)" in reglas.motivo
    assert not reglas_de("lt", _item("spa", subs="spa")).permitido


@pytest.mark.parametrize("original", [None, "Unknown"])
def test_an_unknown_original_blocks(original):
    reglas = reglas_de("lt", _item("eng / lat", original=original))
    assert not reglas.permitido and "no se sabe el idioma original" in reglas.motivo


def test_english_audio_without_any_spanish_is_blocked():
    reglas = reglas_de("lt", _item("eng", subs="fre"))
    assert not reglas.permitido and "doblaje latino" in reglas.motivo


def test_anime_variant():
    assert reglas_de("lt", _item("jpn / lat", original="Japanese"), anime=True).variante == "anime"
    assert reglas_de("lt", _item("jpn", original="Japanese"), anime=True).variante is None  # blocked
    assert reglas_de("lt", _item("jpn / lat", original="Japanese")).variante is None


def test_no_dialogue_passes():
    assert reglas_de("lt", _item("zxx", original="French")).permitido


def test_castilian_audio_is_a_trump_only_on_the_emu_and_spanish_families():
    hay = [{"veredicto": "igual", "aporta_audio": True}]
    assert conclusion_duplicados(hay, trackers.EMU)["nivel"] == "trump"
    assert conclusion_duplicados(hay, trackers.NOBS)["nivel"] == "trump"
    assert conclusion_duplicados(hay, trackers.obtener("lt"))["nivel"] != "trump"


def test_the_argv_has_the_tracker_and_no_manual_name():
    from tests.test_contrato_uploadrr_real import _cmd
    argv = _cmd(tracker="LT", torrent_name=None)
    assert argv[argv.index("-tk") + 1] == "LT" and "-mt" not in argv

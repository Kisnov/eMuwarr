"""Tests de services/emu_format.py."""
from __future__ import annotations

def test_el_ingles_se_escribe_eng_como_los_grupos_de_emuwarez():
    from emuwarez_uploadrr.services.emu_format import build_audio_string, resolve_language
    assert resolve_language("eng") == resolve_language("en") == resolve_language("und", title="English") == "ENG"
    assert build_audio_string("EAC3", "cat / eng", 2) == "CAT-ENG DD+ 2.0"
    assert build_audio_string("EAC3", "eng / spa", 6) == "DUAL DD+ 5.1"


def test_una_lista_guardada_con_el_ing_de_antes_sigue_dando_dual():
    """La biblioteca guarda la lectura de MediaInfo con los códigos de la app ("ING / ESP" antes de pasar a ENG)."""
    from emuwarez_uploadrr.services.emu_format import _split_languages, build_audio_string
    assert _split_languages("ING / ESP") == ["ESP", "ENG"]
    assert build_audio_string("EAC3", "ING / ESP", 6) == "DUAL DD+ 5.1"
    assert build_audio_string("EAC3", "ESP / CAT / ING", 6) == "ESP-CAT-ENG DD+ 5.1"


def test_los_idiomas_van_con_su_codigo_internacional_salvo_esp():
    from emuwarez_uploadrr.services.emu_format import build_audio_string, resolve_language
    assert [resolve_language(c) for c in ("ja", "ko", "de", "fr", "it", "pt", "ca")] == [
        "JPN", "KOR", "GER", "FRA", "ITA", "POR", "CAT"]
    assert build_audio_string("FLAC", "jpn / kor / ger", 2) == "JPN-KOR-GER FLAC 2.0"


def test_una_lista_guardada_con_jap_cor_y_ale_da_los_codigos_nuevos():
    from emuwarez_uploadrr.services.emu_format import _split_languages
    assert _split_languages("JAP / COR / ALE / ESP") == ["ESP", "JPN", "KOR", "GER"]

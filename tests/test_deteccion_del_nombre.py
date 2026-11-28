"""HDR e idiomas que MediaInfo da al nombre del release: lo que dice el fichero, venga como venga."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.services.emu_format import LANG_MAP, format_language
from emuwarez_uploadrr.services.media_probe import detect_hdr

_BT2020 = {"colour_primaries": "BT.2020"}


@pytest.mark.parametrize("video, tokens", [
    # Sin HDR_Format: solo transfer_characteristics dice que es HDR.
    ({**_BT2020, "transfer_characteristics": "HLG"}, ["HDR"]),
    ({**_BT2020, "transfer_characteristics": "PQ"}, ["HDR"]),
    ({**_BT2020, "transfer_characteristics": "SMPTE ST 2084"}, ["HDR"]),
    ({**_BT2020, "transfer_characteristics_Original": "HLG"}, ["HDR"]),
    ({"colour_primaries": "BT.709", "transfer_characteristics": "PQ"}, []),
    ({**_BT2020, "transfer_characteristics": "BT.2020 (10-bit)"}, []),
    # Con HDR_Format, como hasta ahora.
    ({"HDR_Format": "Dolby Vision / SMPTE ST 2086", "HDR_Format_Compatibility": "HDR10"}, ["DV", "HDR"]),
    ({"HDR_Format": "Dolby Vision", **_BT2020, "transfer_characteristics": "PQ"}, ["DV"]),
    ({"HDR_Format": "SMPTE ST 2086", "HDR_Format_Compatibility": "HDR10"}, ["HDR"]),
    ({"HDR_Format": "SMPTE ST 2094 App 4", "HDR_Format_Compatibility": "HDR10+ Profile A"}, ["HDR"]),
    ({"HDR_Format": "SMPTE ST 2094 App 4"}, ["HDR"]),
    ({"HDR_Format_Commercial": "HDR10"}, ["HDR"]),
    ({"HDR_Format": "Dolby Vision", "HDR_Format_Compatibility": "HLG"}, ["DV", "HDR"]),
    ({"colour_primaries": "BT.709", "transfer_characteristics": "BT.709"}, []),
    ({}, []),
])
def test_hdr_de_mediainfo(video, tokens):
    assert detect_hdr(video) == tokens


@pytest.mark.parametrize("formas, token", [
    (("ru", "rus", "Russian"), "RUS"),
    (("zh", "chi", "zho", "Chinese", "zh-Hans"), "CHI"),
    (("nl", "dut", "nld", "Dutch"), "DUT"),
    (("sv", "swe", "Swedish"), "SWE"),
    (("no", "nor", "nb", "nob", "nn", "nno", "Norwegian"), "NOR"),
    (("da", "dan", "Danish"), "DAN"),
    (("fi", "fin", "Finnish"), "FIN"),
    (("pl", "pol", "Polish"), "POL"),
    (("cs", "cze", "ces", "Czech"), "CZE"),
    (("hu", "hun", "Hungarian"), "HUN"),
    (("ro", "rum", "ron", "Romanian"), "RUM"),
    (("el", "gre", "ell", "Greek"), "GRE"),
    (("tr", "tur", "Turkish"), "TUR"),
    (("ar", "ara", "Arabic"), "ARA"),
    (("he", "heb", "Hebrew"), "HEB"),
    (("hi", "hin", "Hindi"), "HIN"),
    (("th", "tha", "Thai"), "THA"),
    (("vi", "vie", "Vietnamese"), "VIE"),
    (("id", "ind", "Indonesian"), "IND"),
    (("uk", "ukr", "Ukrainian"), "UKR"),
    (("bg", "bul", "Bulgarian"), "BUL"),
    (("hr", "hrv", "Croatian"), "HRV"),
    (("sr", "srp", "Serbian"), "SRP"),
    (("sk", "slo", "slk", "Slovak"), "SLO"),
    (("sl", "slv", "Slovenian", "Slovene"), "SLV"),
    (("is", "ice", "isl", "Icelandic"), "ICE"),
    (("eu", "baq", "eus", "Basque"), "EUS"),
    (("gl", "glg", "Galician"), "GAL"),
    (("lv", "lav", "Latvian"), "LAV"),
])
def test_un_idioma_da_un_solo_token_venga_de_donde_venga(formas, token):
    assert {format_language(f) for f in formas} == {token}


@pytest.mark.parametrize("forma, token", [
    ("spa", "ESP"), ("es-419", "LAT"), ("lat", "LAT"), ("eng", "ENG"), ("fre", "FRA"), ("ger", "GER"),
    ("jpn", "JPN"), ("kor", "KOR"), ("ita", "ITA"), ("por", "POR"), ("pt-br", "POR"), ("cat", "CAT"),
    ("ca-valencia", "VAL"), ("zxx", "ZXX"), ("ing", "ENG"), ("ale", "GER"),
])
def test_los_tokens_de_siempre_no_cambian(forma, token):
    assert format_language(forma) == token


def test_todos_los_tokens_son_de_tres_letras():
    assert all(len(t) == 3 for t in LANG_MAP.values())


def test_un_idioma_desconocido_sigue_cayendo_a_su_codigo():
    assert format_language("tlh") == "TLH"


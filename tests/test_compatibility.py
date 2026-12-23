"""Tests for emuwarez_uploadrr/services/compatibility.py — Phase 5B."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.services.compatibility import (
    normalize_title,
    compact_title,
    parse_resolution,
    parse_source,
    compare_resolution,
    compare_source,
    match_request_to_library,
    classify_request_match,
    rank_request_matches,
    emu_override_status,
    tipo_de_peticion,
)


# ---------------------------------------------------------------------------
# emu_override_status
# ---------------------------------------------------------------------------

def test_emu_override_status_reclamado():
    assert emu_override_status("Reclamado") == "Reclamado"
    assert emu_override_status("reclamado") == "Reclamado"
    assert emu_override_status("claimed") == "Reclamado"


def test_emu_override_status_pendiente():
    assert emu_override_status("Pendiente") == "Pendiente"
    assert emu_override_status("pending") == "Pendiente"


def test_emu_override_status_llena():
    assert emu_override_status("Llena") == "Llena"
    assert emu_override_status("filled") == "Llena"
    assert emu_override_status("1") == "Llena"


def test_emu_override_status_open_beats_llena_substring():
    # "Sin llenar" contains "llena" as a substring — must not false-positive.
    assert emu_override_status("Sin llenar") is None
    assert emu_override_status("unfilled") is None
    assert emu_override_status("open") is None


def test_emu_override_status_none_for_empty_or_unknown():
    assert emu_override_status(None) is None
    assert emu_override_status("") is None
    assert emu_override_status("some other status") is None


# ---------------------------------------------------------------------------
# normalize_title
# ---------------------------------------------------------------------------

def test_normalize_title_basic():
    assert normalize_title("The Matrix") == "the matrix"


def test_normalize_title_accents():
    assert normalize_title("Café") == "cafe"


def test_normalize_title_spanish():
    assert normalize_title("El Señor de los Anillos") == "el senor de los anillos"


def test_normalize_title_punctuation():
    assert normalize_title("Spider-Man: No Way Home!") == "spider man no way home"


def test_normalize_title_none():
    assert normalize_title(None) == ""


def test_normalize_title_empty():
    assert normalize_title("") == ""


def test_normalize_title_collapses_whitespace():
    assert normalize_title("  lots   of   spaces  ") == "lots of spaces"


# ---------------------------------------------------------------------------
# compact_title
# ---------------------------------------------------------------------------

def test_compact_title_removes_the():
    assert compact_title("The Matrix") == "matrix"


def test_compact_title_removes_el():
    assert compact_title("El Señor") == "senor"


def test_compact_title_removes_whitespace():
    assert compact_title("Spider Man") == "spiderman"


def test_compact_title_no_article():
    assert compact_title("Interstellar") == "interstellar"


# ---------------------------------------------------------------------------
# parse_resolution
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("value,expected", [
    ("1080p", 1080),
    ("720p", 720),
    ("4K", 2160),
    ("2160p", 2160),
    ("4k", 2160),
    ("480p", 480),
    ("UHD", 2160),
    (None, None),
    ("", None),
    ("SD", None),
    ("unknown", None),
])
def test_parse_resolution(value, expected):
    assert parse_resolution(value) == expected


# ---------------------------------------------------------------------------
# parse_source
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("value,expected", [
    ("BluRay", "bluray"),
    ("blu-ray", "bluray"),
    ("WEB-DL", "webdl"),
    ("WEBDL", "webdl"),
    ("WEBRip", "webrip"),
    ("HDTV", "hdtv"),
    ("BDRemux", "bdremux"),
    # Tipos de las peticiones de eMuwarez y fuentes de la nomenclatura
    ("Remux", "bdremux"),
    ("Encode", "bluray"),
    ("Full Disc", "fulldisc"),
    ("Full BluRay", "fulldisc"),
    ("WEBRIP", "webrip"),
    ("SD", "dvd"),
    ("FDVD", "dvd"),
    (None, None),
    ("", None),
    ("totally-unknown-src", None),
])
def test_parse_source(value, expected):
    assert parse_source(value) == expected


# ---------------------------------------------------------------------------
# compare_resolution
# ---------------------------------------------------------------------------

def test_compare_resolution_no_restriction():
    assert compare_resolution(None, "1080p") is None
    assert compare_resolution("any", "720p") is None
    assert compare_resolution("cualquiera", "1080p") is None


def test_compare_resolution_satisfies():
    assert compare_resolution("1080p", "1080p") is True
    assert compare_resolution("720p", "1080p") is True   # local >= requested


def test_compare_resolution_fails():
    assert compare_resolution("1080p", "720p") is False


def test_compare_resolution_unknown_local():
    assert compare_resolution("1080p", None) is False
    assert compare_resolution("1080p", "SD") is False


def test_compare_resolution_unknown_request():
    # Unrecognised request value → no restriction
    assert compare_resolution("fullhd", "1080p") is None


# ---------------------------------------------------------------------------
# compare_source
# ---------------------------------------------------------------------------

def test_compare_source_no_restriction():
    assert compare_source(None, "BluRay") is None
    assert compare_source("any", "WEB-DL") is None


def test_compare_source_satisfies():
    assert compare_source("WEB-DL", "BluRay") is True   # BluRay > WEB-DL
    assert compare_source("WEB-DL", "WEB-DL") is True   # equal


def test_compare_source_fails():
    assert compare_source("BluRay", "HDTV") is False


def test_compare_source_unknown_local():
    assert compare_source("BluRay", None) is False


def test_una_peticion_de_remux_no_la_cumple_un_webdl():
    """Antes «Remux», «Encode» y «Full Disc» no se reconocían y contaban como «sin restricción»."""
    assert compare_source("Remux", "WEB-DL") is False
    assert compare_source("Remux", "BDRemux") is True
    assert compare_source("Encode", "WEB-DL") is False
    assert compare_source("Encode", "BluRay") is True
    assert compare_source("Full Disc", "BDRemux") is False
    assert compare_source("Full Disc", "Full BluRay") is True


# ---------------------------------------------------------------------------
# match_request_to_library
# ---------------------------------------------------------------------------

def _make_req(**kwargs):
    defaults = {"id": 1, "title": "Test Movie", "tmdb_id": None, "imdb_id": None,
                "requested_resolution": None, "requested_source": None, "emu_status": None}
    defaults.update(kwargs)
    return defaults


def _make_item(**kwargs):
    defaults = {"id": 10, "title": "Test Movie", "tmdb_id": None, "imdb_id": None,
                "resolution": None, "source": None, "local_status": "Disponible",
                "nomenclature_status": "N/A"}
    defaults.update(kwargs)
    return defaults


def test_match_by_tmdb():
    req = _make_req(tmdb_id="12345")
    library = [_make_item(tmdb_id="12345")]
    results = match_request_to_library(req, library)
    assert len(results) == 1
    assert results[0]["id_match"] is True
    assert results[0]["confidence"] == 1.0


def test_match_by_imdb():
    req = _make_req(imdb_id="tt0000001")
    library = [_make_item(imdb_id="tt0000001")]
    results = match_request_to_library(req, library)
    assert len(results) == 1
    assert results[0]["id_match"] is True
    assert results[0]["confidence"] >= 0.9


def test_match_by_exact_title():
    req = _make_req(title="Interstellar")
    library = [_make_item(title="Interstellar")]
    results = match_request_to_library(req, library)
    assert len(results) == 1
    assert results[0]["title_match"] is True


def test_match_by_title_accents():
    req = _make_req(title="El Señor de los Anillos")
    library = [_make_item(title="El senor de los anillos")]
    results = match_request_to_library(req, library)
    assert len(results) == 1
    assert results[0]["title_match"] is True


def test_two_titles_in_other_scripts_are_not_the_same_title():
    """Normalising keeps only a-z and 0-9, so both end up empty: that is not a title match."""
    req = _make_req(title="千と千尋の神隠し")
    library = [_make_item(title="Брат")]
    assert match_request_to_library(req, library) == []


def test_identical_titles_in_other_scripts_match_without_ids():
    """With no ids to compare, the same Japanese or Russian title (punctuation, width or case aside) is a match."""
    req = _make_req(title="千と千尋の神隠し")
    library = [_make_item(id=11, title="千と千尋の 神隠し!"), _make_item(id=12, title="もののけ姫")]
    assert [(r["item"]["id"], r["title_match"], r["confidence"]) for r in match_request_to_library(req, library)] \
        == [(11, True, 0.90)]

    req = _make_req(title="БРАТ")
    library = [_make_item(id=21, title="Брат."), _make_item(id=22, title="Брат 2"), _make_item(id=23, title="Сестры")]
    assert [(r["item"]["id"], r["title_match"], r["confidence"]) for r in match_request_to_library(req, library)] \
        == [(21, True, 0.90)]


def test_different_titles_in_other_scripts_do_not_match_without_ids():
    req = _make_req(title="Левиафан")
    library = [_make_item(title="Брат"), _make_item(title="千と千尋の神隠し"), _make_item(title="!!!")]
    assert match_request_to_library(req, library) == []
    assert match_request_to_library(_make_req(title="!!!"), [_make_item(title="???")]) == []


def test_titles_in_other_scripts_sharing_only_a_number_do_not_match():
    """Normalised to a-z and 0-9 both would be «2»: titles that lose letters are compared whole, as written."""
    req = _make_req(title="Брат 2")
    assert match_request_to_library(req, [_make_item(id=31, title="Сестры 2")]) == []
    assert match_request_to_library(_make_req(title="Сестры 2"), [_make_item(id=32, title="Брат 2")]) == []
    assert match_request_to_library(req, [_make_item(id=33, title="Brat 2")]) == []

    req = _make_req(title="攻殻機動隊 2")
    library = [_make_item(id=41, title="攻殻機動隊 2"), _make_item(id=42, title="もののけ姫 2")]
    assert [(r["item"]["id"], r["title_match"], r["confidence"]) for r in match_request_to_library(req, library)] \
        == [(41, True, 0.90)]


def test_accented_latin_titles_still_match_their_plain_spelling():
    resultado = match_request_to_library(_make_req(title="Amélie"), [_make_item(id=51, title="Amelie")])
    assert [(r["item"]["id"], r["confidence"]) for r in resultado] == [(51, 0.90)]
    req = _make_req(title="El Niño y la garza")
    assert [r["item"]["id"] for r in match_request_to_library(req, [_make_item(id=52, title="El nino y la Garza")])] \
        == [52]


def test_no_match():
    req = _make_req(title="Completely Different Film")
    library = [_make_item(title="Some Other Movie")]
    results = match_request_to_library(req, library)
    assert len(results) == 0


def test_tmdb_beats_title():
    req = _make_req(tmdb_id="111", title="Generic Title", category="Películas")
    library = [
        _make_item(id=10, tmdb_id="111", title="Different Name"),
        _make_item(id=20, tmdb_id=None, title="Generic Title"),
    ]
    results = match_request_to_library(req, library)
    # TMDb match should have higher confidence
    assert results[0]["item"]["id"] == 10
    assert results[0]["id_match"] is True


def test_ids_distintos_no_se_casan_por_titulo():
    """Dune (1984) no atiende una petición de Dune (2021): se llaman igual, pero TMDb dice que no son lo mismo."""
    req = _make_req(title="Dune", tmdb_id="438631")
    assert match_request_to_library(req, [_make_item(title="Dune", tmdb_id="841")]) == []
    req = _make_req(title="Dune", imdb_id="tt1160419")
    assert match_request_to_library(req, [_make_item(title="Dune", imdb_id="tt0087182")]) == []
    # Si a una de las dos le falta el id, el título sigue valiendo.
    assert match_request_to_library(req, [_make_item(title="Dune")])[0]["title_match"] is True


def test_un_id_distinto_descarta_aunque_el_otro_coincida():
    """El mismo número de TMDb puede ser una película y una serie distintas; si el IMDb no coincide, no es lo mismo."""
    req = _make_req(tmdb_id="1399", imdb_id="tt0944947")
    assert match_request_to_library(req, [_make_item(tmdb_id="1399", imdb_id="tt9999999")]) == []
    assert match_request_to_library(req, [_make_item(tmdb_id="1399")])[0]["confidence"] == 1.0


@pytest.mark.parametrize("category,expected", [
    ("Películas", "movie"), ("Pelicula", "movie"), ("Movie", "movie"), ("Movies", "movie"),
    ("Series", "series"), ("TV", "series"),
    ("Documentales", None), ("Musica", None), (None, None),
])
def test_tipo_de_peticion(category, expected):
    assert tipo_de_peticion(category) == expected


def test_anime_request_only_matches_series_when_the_category_excludes_movies():
    library = [_make_item(item_type="movie", tmdb_id="42"), _make_item(item_type="series", tmdb_id="42")]
    req = _make_req(category="Anime", tracker="ihd", tmdb_id="42")
    assert [r["item"]["item_type"] for r in match_request_to_library(req, library)] == ["series"]
    assert len(match_request_to_library({**req, "tracker": "lt"}, library)) == 2


def test_una_pelicula_no_atiende_una_peticion_de_serie():
    """TMDb numera aparte películas y series: el mismo id puede ser una película y una serie distintas."""
    library = [_make_item(id=1, item_type="movie", tmdb_id="1399"),
               _make_item(id=2, item_type="series", tmdb_id="1399")]
    serie = match_request_to_library(_make_req(category="TV", tmdb_id="1399"), library)
    assert [r["item"]["id"] for r in serie] == [2]
    peli = match_request_to_library(_make_req(category="Movie", tmdb_id="1399"), library)
    assert [r["item"]["id"] for r in peli] == [1]
    # Un documental puede ser cualquiera de las dos.
    docu = match_request_to_library(_make_req(category="Documentales", tmdb_id="1399"), library)
    assert sorted(r["item"]["id"] for r in docu) == [1, 2]


def test_un_documental_de_temporada_no_casa_con_una_pelicula():
    """La categoría «Documentales» no dice si es película o serie, pero una petición de temporada sí."""
    library = [_make_item(id=1, item_type="movie", tmdb_id="500"),
               _make_item(id=2, item_type="series", tmdb_id="500"),
               _make_item(id=3, item_type="season", tmdb_id="500", season_number=1)]
    req = _make_req(category="Documentales", tmdb_id="500", req_scope="season", req_season=1)
    assert [r["item"]["id"] for r in match_request_to_library(req, library)] == [2, 3]


def test_una_peticion_de_serie_cae_en_la_serie_y_no_en_sus_capitulos():
    """Temporadas y capítulos llevan el tmdb de la serie: antes cientos de capítulos empataban a 1.0 y
    ganaba el primero que saliera."""
    library = [_make_item(id=5, item_type="episode", tmdb_id="77", season_number=2),
               _make_item(id=4, item_type="season", tmdb_id="77", season_number=2),
               _make_item(id=3, item_type="series", tmdb_id="77")]
    results = match_request_to_library(_make_req(category="Series", tmdb_id="77", req_season=2), library)
    assert [r["item"]["id"] for r in results] == [3, 4]


def test_solo_cuenta_la_temporada_pedida():
    """Todas las temporadas llevan el tmdb de la serie: una petición de la Temporada 3 salía compatible con la 1."""
    library = [_make_item(id=1, item_type="season", tmdb_id="77", season_number=1),
               _make_item(id=2, item_type="season", tmdb_id="77", season_number=2)]
    pedida = match_request_to_library(_make_req(category="Series", tmdb_id="77", req_season=2), library)
    assert [r["item"]["id"] for r in pedida] == [2]
    assert match_request_to_library(_make_req(category="Series", tmdb_id="77", req_season=3), library) == []


# ---------------------------------------------------------------------------
# classify_request_match
# ---------------------------------------------------------------------------

def test_classify_compatible():
    req = _make_req(requested_resolution="1080p", requested_source="WEB-DL")
    item = _make_item(resolution="1080p", source="BluRay")
    result = classify_request_match(req, item, id_match=True)
    assert result["status"] == "Compatible"
    assert result["confidence"] > 0


def test_classify_parcial_resolution_fail():
    req = _make_req(requested_resolution="1080p", requested_source="WEB-DL")
    item = _make_item(resolution="720p", source="WEB-DL")
    result = classify_request_match(req, item, title_match=True)
    assert result["status"] == "Parcial"


def test_classify_not_compatible():
    req = _make_req(requested_resolution="4K", requested_source="BluRay")
    item = _make_item(resolution="720p", source="HDTV")
    result = classify_request_match(req, item)
    assert result["status"] == "No compatible"


def test_classify_filled():
    req = _make_req(emu_status="filled")
    item = _make_item()
    result = classify_request_match(req, item)
    assert result["status"] == "Llena"


@pytest.mark.parametrize("emu_status,expected", [
    ("Lleno", "Llena"),          # real eMuwarez value
    ("Reclamado", "Reclamado"),
    ("Pendiente", "Pendiente"),
])
def test_classify_real_emu_states(emu_status, expected):
    req = _make_req(emu_status=emu_status, requested_resolution="1080p")
    item = _make_item(resolution="1080p", local_status="Disponible")
    assert classify_request_match(req, item, id_match=True)["status"] == expected


def test_sin_llenar_is_open_not_filled():
    """'Sin llenar' (abierta) must NOT be read as 'Llena' just because the word
    'llenar' contains the substring 'llena'."""
    req = _make_req(emu_status="Sin llenar", requested_resolution="1080p")
    item = _make_item(resolution="1080p", local_status="Disponible")
    assert classify_request_match(req, item, id_match=True)["status"] == "Compatible"


def test_classify_no_restriction():
    req = _make_req(requested_resolution=None, requested_source=None)
    item = _make_item(resolution="720p", source="HDTV")
    result = classify_request_match(req, item, id_match=True)
    assert result["status"] == "Compatible"
    assert result["resolution_match"] is None
    assert result["source_match"] is None


def test_classify_reasons_included():
    req = _make_req(requested_resolution="1080p", requested_source="BluRay")
    item = _make_item(resolution="1080p", source="BluRay")
    result = classify_request_match(req, item, id_match=True)
    assert len(result["reasons"]) > 0
    assert any("ID" in r for r in result["reasons"])


# ---------------------------------------------------------------------------
# rank_request_matches
# ---------------------------------------------------------------------------

def test_rank_puts_compatible_first():
    matches = [
        {"compatibility_status": "Parcial", "compatibility_confidence": 0.6, "library_item": {"local_status": "Disponible", "nomenclature_status": "N/A"}},
        {"compatibility_status": "Compatible", "compatibility_confidence": 0.9, "library_item": {"local_status": "Disponible", "nomenclature_status": "Correcta"}},
        {"compatibility_status": "No compatible", "compatibility_confidence": 0.3, "library_item": {"local_status": "Faltante", "nomenclature_status": "N/A"}},
    ]
    ranked = rank_request_matches(matches)
    assert ranked[0]["compatibility_status"] == "Compatible"
    assert ranked[-1]["compatibility_status"] == "No compatible"


def test_rank_compatible_available_correct_nomenclature_first():
    matches = [
        {
            "compatibility_status": "Compatible",
            "compatibility_confidence": 0.9,
            "library_item": {"local_status": "Disponible", "nomenclature_status": "No adaptada"},
        },
        {
            "compatibility_status": "Compatible",
            "compatibility_confidence": 0.9,
            "library_item": {"local_status": "Disponible", "nomenclature_status": "Correcta"},
        },
    ]
    ranked = rank_request_matches(matches)
    assert ranked[0]["library_item"]["nomenclature_status"] == "Correcta"


def test_rank_local_status_parcial_ranks_between_available_and_missing():
    """A Parcial (series/season rollup) local candidate must rank worse
    than a fully Disponible one but better than an unlisted/Faltante one
    isn't guaranteed by this ranking alone — this just documents Parcial
    has its own explicit rank entry instead of an unexplained gap."""
    matches = [
        {"compatibility_status": "Compatible", "compatibility_confidence": 0.9,
         "library_item": {"local_status": "Parcial", "nomenclature_status": "N/A"}},
        {"compatibility_status": "Compatible", "compatibility_confidence": 0.9,
         "library_item": {"local_status": "Disponible", "nomenclature_status": "N/A"}},
    ]
    ranked = rank_request_matches(matches)
    assert ranked[0]["library_item"]["local_status"] == "Disponible"
    assert ranked[1]["library_item"]["local_status"] == "Parcial"


def test_rank_empty():
    assert rank_request_matches([]) == []


def test_not_available_match_is_no_disponible():
    """A spec-compatible match whose file is Faltante becomes 'No disponible',
    not 'Compatible' — so it doesn't pollute the Compatible filter."""
    req = {"tmdb_id": "1", "title": "X", "requested_resolution": "1080p",
           "requested_source": "Any", "emu_status": "open"}
    available = {"tmdb_id": "1", "title": "X", "resolution": "1080p", "source": "WEB-DL",
                 "local_status": "Disponible"}
    missing = {**available, "local_status": "Faltante"}
    assert classify_request_match(req, available, id_match=True)["status"] == "Compatible"
    assert classify_request_match(req, missing, id_match=True)["status"] == "No disponible"


def test_availability_only_downgrades_compatible():
    """The availability override only turns a would-be 'Compatible' into 'No
    disponible' — a spec mismatch keeps its own status (not overridden)."""
    req = {"tmdb_id": "1", "title": "X", "requested_resolution": "2160p",
           "requested_source": "Any", "emu_status": "open"}
    missing = {"tmdb_id": "1", "title": "X", "resolution": "720p", "source": "WEB-DL",
               "local_status": "Faltante"}
    status = classify_request_match(req, missing, id_match=True)["status"]
    assert status != "No disponible" and status != "Compatible"  # a real mismatch


# ---------------------------------------------------------------------------
# peor_resolucion / peor_source: la temporada se juzga por su peor capítulo
# ---------------------------------------------------------------------------

def test_peor_resolucion_y_fuente():
    from emuwarez_uploadrr.services.compatibility import peor_resolucion, peor_source
    assert peor_resolucion(["2160p", "1080p", "1080p"]) == "1080p"
    assert peor_source(["BluRay", "WEB-DL", "WEB-DL"]) == "WEB-DL"
    assert peor_source(["Remux", "WEBRip", "BluRay"]) == "WEBRip"


def test_peor_valor_sin_datos_o_con_uno_desconocido_es_none():
    from emuwarez_uploadrr.services.compatibility import peor_resolucion, peor_source
    assert peor_resolucion([]) is None and peor_source([]) is None
    assert peor_resolucion(["1080p", None]) is None
    assert peor_source(["WEB-DL", "algo raro"]) is None


# ---------------------------------------------------------------------------
# PET-10: documentales (no dicen si son película o serie) y el tvdb
# ---------------------------------------------------------------------------

def test_un_documental_no_se_casa_solo_por_un_tmdb_que_es_de_otra_cosa():
    """El id 1399 es una película y una serie distintas: sin saber de cuál habla la petición, el id solo no basta."""
    req = _make_req(title="Planeta Azul", tmdb_id="1399", category="Documentales")
    library = [
        _make_item(id=1, item_type="movie", title="Otra Pelicula", tmdb_id="1399"),
        _make_item(id=2, item_type="series", title="Otra Serie", tmdb_id="1399"),
    ]
    assert match_request_to_library(req, library) == []


def test_un_documental_se_casa_por_tmdb_si_el_titulo_o_el_imdb_lo_confirman():
    req = _make_req(title="Planeta Azul", tmdb_id="1399", category="Documentales")
    por_titulo = match_request_to_library(req, [_make_item(item_type="series", title="Planeta Azul", tmdb_id="1399")])
    assert por_titulo[0]["id_match"] is True and por_titulo[0]["confidence"] == 1.0
    req = _make_req(title="Planeta Azul", tmdb_id="1399", imdb_id="tt0001", category="Documentales")
    por_imdb = match_request_to_library(req, [_make_item(title="The Blue Planet", tmdb_id="1399", imdb_id="tt0001")])
    assert por_imdb[0]["id_match"] is True


def test_una_pelicula_o_serie_con_categoria_se_casa_por_tmdb_sin_mirar_el_titulo():
    req = _make_req(title="Dune", tmdb_id="438631", category="Películas")
    assert len(match_request_to_library(req, [_make_item(item_type="movie", title="Dune: Parte Uno", tmdb_id="438631")])) == 1


def test_una_peticion_solo_con_tvdb_se_casa_por_tvdb():
    req = _make_req(title="Titulo en otro idioma", category="Series")
    req["tvdb_id"] = "81189"
    library = [
        _make_item(id=1, item_type="series", title="Breaking Bad", tvdb_id="81189"),
        _make_item(id=2, item_type="series", title="Otra", tvdb_id="999"),
    ]
    res = match_request_to_library(req, library)
    assert [r["item"]["id"] for r in res] == [1]
    assert res[0]["id_match"] is True and res[0]["confidence"] == 0.95


def test_dos_tvdb_distintos_no_se_casan_por_titulo():
    """Shameless (UK) y Shameless (US) se llaman igual: con un tvdb distinto son otras series."""
    req = _make_req(title="Shameless", category="Series")
    req["tvdb_id"] = "79744"
    library = [
        _make_item(id=1, item_type="series", title="Shameless", tvdb_id="161511"),
        _make_item(id=2, item_type="series", title="Shameless", tvdb_id="79744"),
        _make_item(id=3, item_type="series", title="Shameless"),
    ]
    assert [r["item"]["id"] for r in match_request_to_library(req, library)] == [2, 3]


def test_un_tvdb_distinto_no_descarta_lo_que_confirma_el_tmdb():
    """El tvdb del tracker puede ir por detrás del de Sonarr: si el tmdb coincide, la serie es esa."""
    req = _make_req(title="Serie", tmdb_id="55", category="Series")
    req["tvdb_id"] = "1"
    assert len(match_request_to_library(req, [_make_item(item_type="series", title="Serie", tmdb_id="55", tvdb_id="2")])) == 1


# ---------------------------------------------------------------------------
# Reclamadas: por ti, por otro o sin saber por quién
# ---------------------------------------------------------------------------

def _reclamada(claimed_by="__sin__", **extra):
    import json as _json
    raw = {"id": 1, "status": "claimed"}
    if claimed_by != "__sin__":
        raw["claimed_by"] = claimed_by
    return _make_req(emu_status="claimed", raw_json=_json.dumps(raw), **extra)


def test_reclamante_lee_el_claimed_by_del_raw_json():
    from emuwarez_uploadrr.services.compatibility import reclamante
    assert reclamante(_reclamada("Gabriel")) == "gabriel"
    assert reclamante(_reclamada({"username": " Gabriel "})) == "gabriel"
    assert reclamante(_reclamada({"name": "Ana"})) == "ana"


@pytest.mark.parametrize("claimed_by", ["__sin__", None, "", 77, {"id": 77}])
def test_reclamante_desconocido_si_no_viene_o_es_un_id(claimed_by):
    from emuwarez_uploadrr.services.compatibility import reclamante
    assert reclamante(_reclamada(claimed_by)) is None
    assert reclamante(_make_req(raw_json="no es json")) is None
    assert reclamante(_make_req()) is None


def test_reclamada_por_ti_por_otro_o_desconocido():
    from emuwarez_uploadrr.services.compatibility import reclamada_por
    assert reclamada_por(_reclamada("GABRIEL"), "gabriel") == "ti"
    assert reclamada_por(_reclamada("Ana"), "Gabriel") == "otro"
    assert reclamada_por(_reclamada(), "Gabriel") == "desconocido"
    assert reclamada_por(_reclamada("Gabriel"), None) == "desconocido"
    assert reclamada_por(_reclamada("Gabriel"), "  ") == "desconocido"
    assert reclamada_por(_make_req(emu_status="unfilled"), "Gabriel") is None
    assert reclamada_por(_make_req(emu_status="filled"), "Gabriel") is None
    # En otro tracker cuenta tu usuario de allí; el de eMuwarez suelto no dice quién eres allí.
    assert reclamada_por(_reclamada("Gabi", tracker="nobs"), {"emu": "Gabriel", "nobs": "gabi"}) == "ti"
    assert reclamada_por(_reclamada("Gabriel", tracker="nobs"), {"emu": "Gabriel", "nobs": "gabi"}) == "otro"
    assert reclamada_por(_reclamada("Gabriel", tracker="nobs"), {"emu": "Gabriel", "nobs": ""}) == "desconocido"
    assert reclamada_por(_reclamada("Gabriel", tracker="nobs"), "Gabriel") == "desconocido"


def test_la_reclamada_por_ti_se_clasifica_por_lo_que_trae_y_las_demas_son_reclamado():
    item = _make_item(resolution="1080p", source="WEB-DL")
    pide = {"requested_resolution": "1080p", "requested_source": "WEB-DL"}
    por_ti = classify_request_match(_reclamada("Gabriel", **pide), item, mi_usuario="gabriel")
    por_otro = classify_request_match(_reclamada("Ana", **pide), item, mi_usuario="gabriel")
    sin_saber = classify_request_match(_reclamada(**pide), item, mi_usuario="gabriel")
    sin_perfil = classify_request_match(_reclamada("Gabriel", **pide), item)
    assert [r["status"] for r in (por_ti, por_otro, sin_saber, sin_perfil)] == [
        "Compatible", "Reclamado", "Reclamado", "Reclamado"]


# ---------------------------------------------------------------------------
# Resolutions and sources the trackers use that the ranks didn't know
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [("540p", 540), ("576i", 576), ("1440p", 1440)])
def test_parse_resolution_tracker_heights(value, expected):
    assert parse_resolution(value) == expected


def test_compare_resolution_540p():
    assert compare_resolution("480p", "540p") is True
    assert compare_resolution("540p", "480p") is False
    assert compare_resolution("540p", "720p") is True
    assert compare_resolution("576p", "576i") is True


def test_compare_source_mhd():
    assert parse_source("MHD") == "mhd"
    assert compare_source("MHD", "BluRay") is True
    assert compare_source("MHD", "WEB-DL") is False
    assert compare_source("BluRay", "MHD") is False
    assert compare_source("WEB-DL", "MHD") is True

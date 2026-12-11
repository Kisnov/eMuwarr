"""Tráiler: el de TMDb (pegado del fork, castellano primero y también en series)."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from src.databases.tmdb import TMDbHandler
from src.utils.descgen import DescControl, DescGenerator


def _video(key, lang, site="YouTube", tipo="Trailer"):
    return {"key": key, "iso_639_1": lang, "site": site, "type": tipo}


def _youtube(*videos):
    return TMDbHandler._get_youtube_trailer(None, {"id": 1, "videos": {"results": list(videos)}})


# --- Elección del tráiler en TMDb ------------------------------------------

def test_el_trailer_en_castellano_va_primero():
    assert _youtube(_video("EN", "en"), _video("ES", "es")) == "ES"


def test_sin_castellano_se_queda_el_que_haya():
    assert _youtube(_video("EN", "en"), _video("FR", "fr")) == "EN"


def test_solo_cuentan_los_trailers_de_youtube():
    assert _youtube(_video("TEASER", "es", tipo="Teaser"), _video("VIMEO", "es", site="Vimeo"), _video("EN", "en")) == "EN"


def test_sin_videos_no_hay_trailer():
    assert _youtube() is None
    assert TMDbHandler._get_youtube_trailer(None, {"id": 1}) is None


def test_la_peticion_a_tmdb_pide_videos_en_castellano():
    """Sin include_video_language TMDb solo devuelve los vídeos en inglés y el
    castellano no llega nunca a _get_youtube_trailer."""
    capturado = {}

    class Parada(Exception):
        pass

    async def get(endpoint, params):
        capturado.update(params)
        raise Parada

    tmdb = TMDbHandler({"DEFAULT": {"tmdb": "x"}})
    tmdb.client.get = get

    async def sin_espera():
        return None

    tmdb.rate_limit = sin_espera
    with pytest.raises(Parada):
        asyncio.run(tmdb._fetch_tmdb_metadata({"category": "TV", "tmdb": 37854}))
    assert capturado["include_video_language"].split(",")[0] == "es"
    assert "videos" in capturado["append_to_response"]


def test_sin_trailer_vale_un_teaser_y_luego_un_clip():
    """eMuwarez exige tráiler: sin ningún «Trailer», mejor un teaser (y si no, un clip) que nada."""
    assert _youtube(_video("CLIP", "es", tipo="Clip"), _video("TEASER", "en", tipo="Teaser")) == "TEASER"
    assert _youtube(_video("BTS", "es", tipo="Behind the Scenes"), _video("CLIP", "en", tipo="Clip")) == "CLIP"
    assert _youtube(_video("BTS", "es", tipo="Behind the Scenes")) is None


def test_a_igual_tipo_castellano_luego_ingles_luego_el_resto():
    assert _youtube(_video("KO", "ko"), _video("EN", "en")) == "EN"
    assert _youtube(_video("KO", "ko"), _video("FR", "fr")) == "KO"


# --- Las peticiones extra: idioma original y temporada --------------------

class _Respuesta:
    def __init__(self, datos):
        self.datos = datos

    def raise_for_status(self):
        if isinstance(self.datos, Exception):
            raise self.datos

    def json(self):
        return self.datos


def _tmdb(respuestas: dict):
    """Un TMDbHandler cuyo cliente responde por endpoint (sin red) y apunta lo que se pide."""
    tmdb = TMDbHandler({"DEFAULT": {"tmdb": "x"}})
    pedidas = []

    async def get(endpoint, params):
        pedidas.append((endpoint, params))
        return _Respuesta(respuestas.get(endpoint, {"results": []}))

    async def sin_espera():
        return None

    tmdb.client.get = get
    tmdb.rate_limit = sin_espera
    return tmdb, pedidas


def test_sin_trailer_busca_en_el_idioma_original():
    tmdb, pedidas = _tmdb({"/tv/7/videos": {"results": [_video("KO", "ko")]}})
    meta = {"category": "TV", "tmdb": 7, "youtube": None, "youtube_tipo": None}
    assert asyncio.run(tmdb._trailer_en_idioma_original(meta, {"original_language": "ko"})) == {
        "youtube": "KO", "youtube_tipo": "Trailer"}
    assert pedidas == [("/tv/7/videos", {"api_key": "x", "include_video_language": "ko"})]


def test_el_idioma_original_no_quita_un_teaser_por_otro_teaser():
    tmdb, _ = _tmdb({"/movie/7/videos": {"results": [_video("KO", "ko", tipo="Teaser")]}})
    meta = {"category": "MOVIE", "tmdb": 7, "youtube": "ES", "youtube_tipo": "Teaser"}
    assert asyncio.run(tmdb._trailer_en_idioma_original(meta, {"original_language": "ko"})) == {}


@pytest.mark.parametrize("original", ["es", "en", "xx", "", None])
def test_en_castellano_ingles_o_sin_idioma_no_hay_peticion_extra(original):
    tmdb, pedidas = _tmdb({})
    meta = {"category": "MOVIE", "tmdb": 7, "youtube": None, "youtube_tipo": None}
    assert asyncio.run(tmdb._trailer_en_idioma_original(meta, {"original_language": original})) == {}
    assert pedidas == []


def test_una_temporada_sin_trailer_de_la_serie_usa_el_suyo():
    tmdb, pedidas = _tmdb({"/tv/7/season/6/videos": {"results": [_video("T6", "es")]}})
    meta = {"category": "TV", "tmdb": "7", "season_int": 6, "youtube": None, "tmdb_original_language": "ko"}
    assert asyncio.run(tmdb.trailer_de_temporada(meta)) == {"youtube": "T6", "youtube_tipo": "Trailer"}
    assert pedidas == [("/tv/7/season/6/videos", {"api_key": "x", "include_video_language": "es,en,ko,null"})]


def test_el_trailer_de_la_temporada_gana_al_teaser_de_la_serie():
    tmdb, _ = _tmdb({"/tv/7/season/2/videos": {"results": [_video("T2", "en")]}})
    meta = {"category": "TV", "tmdb": 7, "season_int": 2, "youtube": "TEASER", "youtube_tipo": "Teaser"}
    assert asyncio.run(tmdb.trailer_de_temporada(meta))["youtube"] == "T2"


def test_con_un_trailer_de_la_serie_no_mira_la_temporada():
    tmdb, pedidas = _tmdb({})
    meta = {"category": "TV", "tmdb": 7, "season_int": 2, "youtube": "SERIE", "youtube_tipo": "Trailer"}
    assert asyncio.run(tmdb.trailer_de_temporada(meta)) == {}
    assert pedidas == []


@pytest.mark.parametrize("meta", [
    {"category": "MOVIE", "tmdb": 7, "season_int": 1},
    {"category": "TV", "tmdb": "0", "season_int": 1},
    {"category": "TV", "tmdb": 7},
])
def test_sin_serie_o_sin_temporada_no_pide_nada(meta):
    tmdb, pedidas = _tmdb({})
    assert asyncio.run(tmdb.trailer_de_temporada(meta)) == {}
    assert pedidas == []


def test_si_tmdb_falla_la_subida_sigue_sin_trailer():
    tmdb, _ = _tmdb({"/tv/7/season/1/videos": RuntimeError("caído")})
    meta = {"category": "TV", "tmdb": 7, "season_int": 1, "youtube": None}
    assert asyncio.run(tmdb.trailer_de_temporada(meta)) == {}


# --- El tráiler en la descripción ------------------------------------------

def _escribir(fichero, *, categoria, add_trailer=True, tracker="EMU", youtube="KEY", control=None):
    gen = DescGenerator({"DEFAULT": {"add_trailer": add_trailer, "add_logo": False}}, Path("."))
    meta = {"category": categoria, "youtube": youtube}
    asyncio.run(gen._write_media_elements(fichero, meta, tracker, control or DescControl()))
    return fichero.texto


@pytest.mark.parametrize("categoria", ["MOVIE", "TV"])
def test_peliculas_y_series_llevan_trailer(fichero, categoria):
    assert _escribir(fichero, categoria=categoria) == "[center][youtube]KEY[/youtube][/center]"


def test_sin_add_trailer_no_se_escribe(fichero):
    assert _escribir(fichero, categoria="TV", add_trailer=False) == ""


def test_sin_clave_de_youtube_no_se_escribe(fichero):
    assert _escribir(fichero, categoria="MOVIE", youtube=None) == ""


@pytest.mark.parametrize("tracker", ["AITHER", "CBR", "OE", "TMG", "TL"])
def test_los_trackers_que_no_lo_admiten_no_lo_llevan(fichero, tracker):
    assert _escribir(fichero, categoria="MOVIE", tracker=tracker) == ""


def test_el_marcador_de_la_descripcion_puede_quitarlo(fichero):
    assert _escribir(fichero, categoria="MOVIE", control=DescControl(include_trailer=False)) == ""


# --- El de reserva: el pegado en eMuwarr y el de AniList --------------------

import httpx  # noqa: E402

from src.databases.anilist import AniListHandler  # noqa: E402
from src.videoprocessor import VideoProcessor  # noqa: E402


class _AniList:
    def __init__(self, datos):
        self.datos, self.pedidas = datos, []

    async def post(self, url, json):
        self.pedidas.append(json["variables"])
        return _Respuesta(self.datos)

    async def aclose(self):
        self.cerrado = True


def _anilist(datos):
    handler = AniListHandler()

    async def sin_espera():
        return None

    handler.rate_limit = sin_espera
    handler.client = _AniList(datos)
    return handler


def test_anilist_da_su_trailer_de_youtube():
    handler = _anilist({"data": {"Media": {"trailer": {"id": "AbC123-_xyz", "site": "youtube"}}}})
    assert asyncio.run(handler.trailer(21)) == {"youtube": "AbC123-_xyz", "youtube_tipo": "Trailer"}
    assert handler.client.pedidas == [{"idMal": 21}] and handler.client.cerrado


@pytest.mark.parametrize("datos", [
    {"data": {"Media": {"trailer": {"id": "x2abc", "site": "dailymotion"}}}},
    {"data": {"Media": {"trailer": None}}},
    {"data": {"Media": {"trailer": "AbC123-_xyz"}}},  # not an object
    {"data": {"Media": {"trailer": {"id": "x[/youtube][b]", "site": "youtube"}}}},  # not a YouTube id
    {"data": {"Media": {"trailer": {"id": 12345678901, "site": "youtube"}}}},
    {"data": {"Media": None}},
    {"errors": [{"message": "Not Found."}], "data": None},
    httpx.ConnectError("caído"),
])
def test_anilist_sin_trailer_de_youtube_no_da_nada(datos):
    assert asyncio.run(_anilist(datos).trailer(21)) == {}


def _reserva(meta, monkeypatch, anilist=None):
    pedidas = []

    async def trailer(self, mal_id):
        pedidas.append(mal_id)
        return anilist or {}

    monkeypatch.setattr(AniListHandler, "trailer", trailer)
    return asyncio.run(VideoProcessor._fallback_trailer(meta)), pedidas


def test_el_pegado_en_emuwarr_gana_al_de_tmdb(monkeypatch):
    meta = {"youtube": "TMDB", "youtube_tipo": "Teaser", "youtube_manual": "PEGADO", "mal_id": 21}
    assert _reserva(meta, monkeypatch) == ({"youtube": "PEGADO", "youtube_tipo": "Trailer"}, [])


def test_un_anime_sin_trailer_en_tmdb_usa_el_de_anilist(monkeypatch):
    anilist = {"youtube": "ANI", "youtube_tipo": "Trailer"}
    assert _reserva({"youtube": None, "mal_id": 21}, monkeypatch, anilist) == (anilist, [21])


@pytest.mark.parametrize("meta", [
    {"youtube": "TMDB", "mal_id": 21},  # TMDb ya tiene uno
    {"youtube": None, "mal_id": 0},  # no es anime (o AniList no lo casó)
    {"youtube": None},
    {"youtube": None, "mal_id": "no"},
])
def test_sin_mal_id_o_con_el_de_tmdb_no_pregunta_a_anilist(meta, monkeypatch):
    assert _reserva(meta, monkeypatch) == ({}, [])


# --- Matching an anime on AniList (its MAL id is what finds the trailer) ----------

class _Busqueda:
    """AniList's search: answers each search term with what `respuestas` has for it (nothing otherwise)."""

    def __init__(self, respuestas):
        self.respuestas, self.buscadas = respuestas, []

    async def post(self, url, json):
        termino = json["variables"]["search"]
        self.buscadas.append(termino)
        return _Respuesta({"data": {"Page": {"media": self.respuestas.get(termino, [])}}})


def _roujin_z(season_year=None):
    return {"id": 9100, "idMal": 2000, "title": {"romaji": "Roujin Z", "english": "Roujin Z", "native": "老人Ｚ"},
            "seasonYear": season_year, "startDate": {"year": 1991}, "episodes": 1}


def _busca(respuestas, titulo, year, fallback):
    handler = AniListHandler()

    async def sin_espera():
        return None

    handler.rate_limit = sin_espera
    handler.client = _Busqueda(respuestas)
    return asyncio.run(handler.get_romaji(titulo, None, year, fallback)), handler.client.buscadas


def test_un_titulo_latino_tambien_se_busca_tal_cual():
    """«roujinz» (the squashed search) finds nothing on AniList; «Roujin Z» as written does."""
    resultado, buscadas = _busca({"Roujin Z": [_roujin_z()]}, "老人Z", "1991", ["Roujin Z"])
    assert resultado[1] == 2000 and resultado[3] == "1991"
    assert buscadas == ["老人Z", "roujinz", "Roujin Z"]


def test_el_titulo_nativo_casa_aunque_anilist_lo_escriba_en_ancho_completo():
    """TMDb writes 老人Z and AniList 老人Ｚ: NFKC makes them the same title."""
    resultado, buscadas = _busca({"老人Z": [_roujin_z(1991)]}, "老人Z", "1991", ["Roujin Z"])
    assert resultado[1] == 2000 and buscadas == ["老人Z"]


def test_el_ano_sale_de_la_fecha_de_estreno_y_uno_que_no_cuadra_se_descarta():
    assert _busca({"Roujin Z": [_roujin_z()]}, "Roujin Z", "1991", [])[0][1] == 2000  # no seasonYear: startDate
    assert _busca({"Roujin Z": [_roujin_z()]}, "Roujin Z", "2005", [])[0][1] == 0
    sin_ano = {**_roujin_z(), "startDate": None}
    assert _busca({"Roujin Z": [sin_ano]}, "Roujin Z", "1991", [])[0][1] == 2000  # nothing to contradict it


def test_un_titulo_parecido_pero_distinto_no_casa():
    otro = {**_roujin_z(1991), "title": {"romaji": "Roujin Hoken", "english": None, "native": "老人保険"}}
    assert _busca({"Roujin Z": [otro]}, "Roujin Z", "1991", [])[0][1] == 0


def test_con_dos_del_mismo_titulo_gana_el_del_ano_pedido():
    sin_ano = {**_roujin_z(), "idMal": 1, "startDate": None}
    assert _busca({"Roujin Z": [sin_ano, _roujin_z()]}, "Roujin Z", "1991", [])[0][1] == 2000


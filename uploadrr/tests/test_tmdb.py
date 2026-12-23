"""TMDb con el id que da la app (-tmdb, -c, -ua): un fallo no cambia de obra ni pregunta por teclado."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from src.databases import tmdb as modulo
from src.databases.tmdb import TMDbHandler


@pytest.fixture
def tmdb(monkeypatch):
    handler = TMDbHandler({"DEFAULT": {"tmdb": "x"}})

    async def nada(*_a, **_k):
        return None

    handler.rate_limit = nada
    monkeypatch.setattr(modulo.asyncio, "sleep", nada)
    return handler


def test_un_corte_no_cambia_la_categoria_del_id_dado(tmdb):
    """tv/603 y movie/603 son obras distintas: reintentar con la otra categoría subía los datos de otra."""
    pedidas = []

    async def get(endpoint, params):
        pedidas.append(endpoint)
        raise httpx.ReadTimeout("corte")

    tmdb.client.get = get
    meta = asyncio.run(tmdb.tmdb_other_meta({"category": "MOVIE", "tmdb": "603", "tmdb_manual": "603", "unattended": True}))

    assert set(pedidas) == {"/movie/603"}
    assert meta["category"] == "MOVIE"


def test_un_404_desatendido_no_pregunta(tmdb, monkeypatch):
    def preguntar(*_a, **_k):
        raise AssertionError("no hay teclado")

    pedidas = []

    async def get(endpoint, params):
        pedidas.append(endpoint)
        peticion = httpx.Request("GET", "https://api.themoviedb.org/3" + endpoint)
        raise httpx.HTTPStatusError("404", request=peticion, response=httpx.Response(404, request=peticion))

    monkeypatch.setattr(modulo.Prompt, "ask", preguntar)
    tmdb.client.get = get
    meta = asyncio.run(tmdb.tmdb_other_meta({"category": "MOVIE", "tmdb": "603", "tmdb_manual": "603", "unattended": True}))

    assert meta["tmdb_not_found"] is True
    assert pedidas == ["/movie/603"]  # un id que no existe no se vuelve a pedir


def test_el_idioma_original_es_el_codigo_de_tmdb_aunque_imdb_de_su_nombre(tmdb):
    """Al reanudar ya hay id de IMDb, que da «Spanish»: get_audio lo compara con los códigos de MediaInfo («es») y el
    nombre de los siguientes trackers salía DUBBED."""
    datos = {"title": "The Title", "original_title": "El Titulo", "original_language": "es", "release_date": "2024-01-02",
             "adult": False, "overview": "", "external_ids": {"imdb_id": "tt0088109"}}
    meta = {"category": "MOVIE", "imdb_id": "0088109"}

    resultado = asyncio.run(tmdb._parse_tmdb_data(datos, meta, "", "Spanish"))

    assert (resultado["original_language"], resultado["tmdb_original_language"]) == ("es", "es")
    sin_codigo = asyncio.run(tmdb._parse_tmdb_data({**datos, "original_language": ""}, meta, "", "Spanish"))
    assert sin_codigo["original_language"] == "Spanish"

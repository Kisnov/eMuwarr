"""An IMDb id that is a TV episode is never the IMDb of a film (src/databases/imdb.py)."""

import asyncio
from types import SimpleNamespace

from src.databases import imdb as modulo
from src.databases.imdb import IMDbHandler


def _titulo(kind, id_="1", title="Dune", year=2021):
    return SimpleNamespace(kind=kind, id=id_, title=title, year=year)


def _meta(**extra):
    return {"category": "MOVIE", "imdb_id": "7654321", "imdb": "tt7654321", "filename": "Dune", "search_year": 2021, **extra}


def _con_tipos(monkeypatch, tipos, busqueda=()):
    """get_movie answers the kind in `tipos[id]`; search_title lists `busqueda`."""
    consultados = []

    def get_movie(imdb_id):
        consultados.append(imdb_id)
        return SimpleNamespace(kind=tipos[imdb_id])

    monkeypatch.setattr(modulo, "get_movie", get_movie)
    monkeypatch.setattr(modulo, "search_title", lambda _q: SimpleNamespace(titles=list(busqueda)))
    return consultados


def test_un_episodio_se_descarta_para_una_pelicula(monkeypatch, capsys):
    _con_tipos(monkeypatch, {"7654321": "tvEpisode"})
    meta = asyncio.run(IMDbHandler().descartar_episodio(_meta(imdb_info={"x": 1})))

    assert meta["imdb_id"] == "0"
    assert meta["imdb"] == ""
    assert "imdb_info" not in meta
    assert "episodio de TV" in capsys.readouterr().out


def test_tras_descartar_se_busca_otra_vez_sin_episodios(monkeypatch):
    _con_tipos(
        monkeypatch,
        {"7654321": "tvEpisode"},
        busqueda=[_titulo("tvEpisode", "7654321"), _titulo("movie", "1160419")],
    )
    meta = asyncio.run(IMDbHandler().descartar_episodio(_meta()))

    assert meta["imdb_id"] == "1160419"
    assert meta["imdb"] == "tt1160419"


def test_la_busqueda_salta_los_episodios(monkeypatch):
    monkeypatch.setattr(
        modulo,
        "search_title",
        lambda _q: SimpleNamespace(titles=[_titulo("tvEpisode", "9"), _titulo("movie", "2")]),
    )
    assert asyncio.run(IMDbHandler().search_imdb("Dune", 2021)) == "2"


def test_si_solo_hay_episodios_la_busqueda_no_encuentra_nada(monkeypatch):
    monkeypatch.setattr(modulo, "search_title", lambda _q: SimpleNamespace(titles=[_titulo("tvEpisode", "9")]))
    assert asyncio.run(IMDbHandler().search_imdb("Dune", 2021)) == "0"


def test_una_pelicula_con_imdb_de_pelicula_no_cambia(monkeypatch):
    _con_tipos(monkeypatch, {"7654321": "movie"})
    meta = asyncio.run(IMDbHandler().descartar_episodio(_meta()))

    assert meta["imdb_id"] == "7654321"
    assert meta["imdb"] == "tt7654321"


def test_una_serie_no_se_toca_ni_se_consulta(monkeypatch):
    consultados = _con_tipos(monkeypatch, {"7654321": "tvEpisode"})
    meta = asyncio.run(IMDbHandler().descartar_episodio(_meta(category="TV")))

    assert meta["imdb_id"] == "7654321"
    assert consultados == []


def test_sin_imdb_no_se_consulta(monkeypatch):
    consultados = _con_tipos(monkeypatch, {})
    meta = asyncio.run(IMDbHandler().descartar_episodio(_meta(imdb_id="0", imdb="")))

    assert meta["imdb_id"] == "0"
    assert consultados == []


def test_si_imdb_no_responde_se_conserva_el_id(monkeypatch):
    """The check is a filter, not a gate: without an answer the upload goes on with the id it had."""

    def get_movie(_id):
        raise RuntimeError("corte")

    monkeypatch.setattr(modulo, "get_movie", get_movie)
    meta = asyncio.run(IMDbHandler().descartar_episodio(_meta()))

    assert meta["imdb_id"] == "7654321"

"""An IMDb id that is a TV episode is never the IMDb of a film (src/databases/imdb.py)."""

import asyncio
from types import SimpleNamespace

from src.databases import imdb as modulo
from src.databases.imdb import IMDbHandler


def _title(kind, id_="1", title="Dune", year=2021):
    return SimpleNamespace(kind=kind, id=id_, title=title, year=year)


def _meta(**extra):
    return {"category": "MOVIE", "imdb_id": "7654321", "imdb": "tt7654321", "filename": "Dune", "search_year": 2021, **extra}


def _with_kinds(monkeypatch, kinds, results=()):
    """get_movie answers the kind in `kinds[id]`; search_title lists `results`."""
    queried = []

    def get_movie(imdb_id):
        queried.append(imdb_id)
        return SimpleNamespace(kind=kinds[imdb_id])

    monkeypatch.setattr(modulo, "get_movie", get_movie)
    monkeypatch.setattr(modulo, "search_title", lambda _q: SimpleNamespace(titles=list(results)))
    return queried


def test_an_episode_is_dropped_for_a_film(monkeypatch, capsys):
    _with_kinds(monkeypatch, {"7654321": "tvEpisode"})
    meta = asyncio.run(IMDbHandler().drop_episode_id(_meta(imdb_info={"x": 1})))

    assert meta["imdb_id"] == "0"
    assert meta["imdb"] == ""
    assert "imdb_info" not in meta
    assert "episodio de TV" in capsys.readouterr().out


def test_after_dropping_it_searches_again_without_episodes(monkeypatch):
    _with_kinds(
        monkeypatch,
        {"7654321": "tvEpisode"},
        results=[_title("tvEpisode", "7654321"), _title("movie", "1160419")],
    )
    meta = asyncio.run(IMDbHandler().drop_episode_id(_meta()))

    assert meta["imdb_id"] == "1160419"
    assert meta["imdb"] == "tt1160419"


def test_la_results_salta_los_episodios(monkeypatch):
    monkeypatch.setattr(
        modulo,
        "search_title",
        lambda _q: SimpleNamespace(titles=[_title("tvEpisode", "9"), _title("movie", "2")]),
    )
    assert asyncio.run(IMDbHandler().search_imdb("Dune", 2021)) == "2"


def test_si_solo_hay_episodios_la_results_no_encuentra_nada(monkeypatch):
    monkeypatch.setattr(modulo, "search_title", lambda _q: SimpleNamespace(titles=[_title("tvEpisode", "9")]))
    assert asyncio.run(IMDbHandler().search_imdb("Dune", 2021)) == "0"


def test_a_film_with_a_film_imdb_is_unchanged(monkeypatch):
    _with_kinds(monkeypatch, {"7654321": "movie"})
    meta = asyncio.run(IMDbHandler().drop_episode_id(_meta()))

    assert meta["imdb_id"] == "7654321"
    assert meta["imdb"] == "tt7654321"


def test_a_series_is_left_alone_and_not_queried(monkeypatch):
    queried = _with_kinds(monkeypatch, {"7654321": "tvEpisode"})
    meta = asyncio.run(IMDbHandler().drop_episode_id(_meta(category="TV")))

    assert meta["imdb_id"] == "7654321"
    assert queried == []


def test_without_imdb_nothing_is_queried(monkeypatch):
    queried = _with_kinds(monkeypatch, {})
    meta = asyncio.run(IMDbHandler().drop_episode_id(_meta(imdb_id="0", imdb="")))

    assert meta["imdb_id"] == "0"
    assert queried == []


def test_if_imdb_does_not_answer_the_id_is_kept(monkeypatch):
    """The check is a filter, not a gate: without an answer the upload goes on with the id it had."""

    def get_movie(_id):
        raise RuntimeError("cut")

    monkeypatch.setattr(modulo, "get_movie", get_movie)
    meta = asyncio.run(IMDbHandler().drop_episode_id(_meta()))

    assert meta["imdb_id"] == "7654321"

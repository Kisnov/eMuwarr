"""A library sync rewrites only the rows that changed: an unchanged row gets only the walk's mark (last_seen_at), in
bulk, and the end-of-walk pruning still sees it. All HTTP is mocked."""
from __future__ import annotations

from unittest.mock import patch

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.services.instances import list_instances
from emuwarez_uploadrr.services.library import sync_instance


def _conn(tipo: str):
    conn = connect(":memory:")
    init_db(conn)
    conn.execute("INSERT INTO instances (type, name, url, api_key, enabled) VALUES (?, ?, ?, ?, 1)",
                 (tipo, f"Test {tipo}", f"http://{tipo}:1", "key"))
    conn.commit()
    # Counts every upsert rewrite (its DO UPDATE sets raw_json; the bulk mark sets last_seen_at alone) and every
    # season rollup write (it sets size_bytes), per item type.
    conn.executescript("""
        CREATE TEMP TABLE reescrituras (item_type TEXT);
        CREATE TEMP TRIGGER cuenta_upsert AFTER UPDATE OF raw_json ON library_items
        BEGIN INSERT INTO reescrituras VALUES (NEW.item_type); END;
        CREATE TEMP TRIGGER cuenta_rollup AFTER UPDATE OF size_bytes ON library_items
        WHEN NEW.item_type = 'season' BEGIN INSERT INTO reescrituras VALUES ('rollup'); END;
    """)
    return conn


@pytest.fixture
def radarr_conn():
    conn = _conn("radarr")
    yield conn
    conn.close()


@pytest.fixture
def sonarr_conn():
    conn = _conn("sonarr")
    yield conn
    conn.close()


def _reescrituras(conn) -> dict[str, int]:
    filas = conn.execute("SELECT item_type, COUNT(*) FROM reescrituras GROUP BY item_type").fetchall()
    conn.execute("DELETE FROM reescrituras")
    return {tipo: n for tipo, n in filas}


def _marcas(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT DISTINCT last_seen_at FROM library_items")}


def _movie(movie_id: int, title: str) -> dict:
    return {
        "id": movie_id, "title": title, "year": 2020, "tmdbId": movie_id + 10000, "overview": "x" * 3000,
        "movieFile": {"id": movie_id * 10, "path": f"/movies/{title}.mkv", "size": 1000000,
                      "quality": {"quality": {"name": "WEB-DL-1080p"}}},
    }


def _sync_radarr(conn, movies):
    instance = list_instances(conn)[0]
    with (
        patch("emuwarez_uploadrr.integrations.radarr.get_movies", return_value=movies),
        patch("emuwarez_uploadrr.integrations.radarr.get_queue", return_value=[]),
    ):
        return sync_instance(conn, instance)


def test_an_unchanged_film_is_not_rewritten_but_keeps_being_seen(radarr_conn):
    movies = [_movie(i, f"Peli {i}") for i in range(1, 6)]
    _sync_radarr(radarr_conn, movies)
    primera = _marcas(radarr_conn)
    _reescrituras(radarr_conn)
    raw_antes = dict(radarr_conn.execute("SELECT external_id, raw_json FROM library_items").fetchall())

    _sync_radarr(radarr_conn, movies)

    assert _reescrituras(radarr_conn) == {}
    segunda = _marcas(radarr_conn)
    assert len(segunda) == 1 and segunda != primera  # every row carries the new walk's mark
    assert dict(radarr_conn.execute("SELECT external_id, raw_json FROM library_items").fetchall()) == raw_antes


def test_a_changed_film_is_rewritten_alone(radarr_conn):
    movies = [_movie(i, f"Peli {i}") for i in range(1, 4)]
    _sync_radarr(radarr_conn, movies)
    _reescrituras(radarr_conn)

    movies[1] = {**movies[1], "movieFile": {**movies[1]["movieFile"], "size": 2000000}}
    _sync_radarr(radarr_conn, movies)

    assert _reescrituras(radarr_conn) == {"movie": 1}
    assert radarr_conn.execute("SELECT size_bytes FROM library_items WHERE external_id = '2'").fetchone()[0] == 2000000


def test_a_film_radarr_no_longer_lists_is_still_pruned(radarr_conn):
    movies = [_movie(i, f"Peli {i}") for i in range(1, 4)]
    _sync_radarr(radarr_conn, movies)
    _sync_radarr(radarr_conn, movies)  # unchanged walk: the marks went in bulk

    _sync_radarr(radarr_conn, movies[:2])

    assert {r[0] for r in radarr_conn.execute("SELECT external_id FROM library_items")} == {"1", "2"}


def test_films_marked_in_several_batches_all_survive(radarr_conn, monkeypatch):
    from emuwarez_uploadrr.services.library import sync as sync_mod
    monkeypatch.setattr(sync_mod, "_VISTOS_POR_LOTE", 2)
    movies = [_movie(i, f"Peli {i}") for i in range(1, 8)]
    _sync_radarr(radarr_conn, movies)
    _sync_radarr(radarr_conn, movies)
    assert len(_marcas(radarr_conn)) == 1

    _sync_radarr(radarr_conn, movies[:-1])

    assert radarr_conn.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 6


def _series(series_id: int = 1) -> dict:
    return {
        "id": series_id, "title": "Serie", "year": 2021, "tvdbId": 20000 + series_id, "titleSlug": "serie",
        "path": "/tv/Serie", "statistics": {"episodeCount": 3, "episodeFileCount": 3},
        "seasons": [{"seasonNumber": 1, "statistics": {"episodeCount": 3, "episodeFileCount": 3,
                                                        "totalEpisodeCount": 3}}],
    }


def _episode(ep_id: int) -> dict:
    return {"id": ep_id, "seriesId": 1, "seasonNumber": 1, "episodeNumber": ep_id, "title": f"Episode {ep_id}",
            "hasFile": True, "episodeFileId": ep_id * 10}


def _file(ep_id: int, size: int = 500000) -> dict:
    return {"id": ep_id * 10, "path": f"/tv/Serie/S01E{ep_id:02d}.mkv", "size": size,
            "quality": {"quality": {"name": "WEBRip-1080p"}}}


def _sync_sonarr(conn, episodes, files, *, get_episodes=None):
    instance = list_instances(conn)[0]
    with (
        patch("emuwarez_uploadrr.integrations.sonarr.get_series", return_value=[_series()]),
        patch("emuwarez_uploadrr.integrations.sonarr.get_queue", return_value=[]),
        patch("emuwarez_uploadrr.integrations.sonarr.get_episodes",
              **({"side_effect": get_episodes} if get_episodes else {"return_value": episodes})),
        patch("emuwarez_uploadrr.integrations.sonarr.get_episode_files", return_value=files),
    ):
        return sync_instance(conn, instance, include_episodes=True)


def test_an_unchanged_series_its_season_and_episodes_are_not_rewritten(sonarr_conn):
    episodes, files = [_episode(i) for i in (1, 2, 3)], [_file(i) for i in (1, 2, 3)]
    _sync_sonarr(sonarr_conn, episodes, files)
    season = sonarr_conn.execute(
        "SELECT resolution, size_bytes FROM library_items WHERE item_type = 'season'").fetchone()
    assert tuple(season) == ("1080p", 1500000)  # the rollup ran
    _reescrituras(sonarr_conn)

    _sync_sonarr(sonarr_conn, episodes, files)

    assert _reescrituras(sonarr_conn) == {}
    assert len(_marcas(sonarr_conn)) == 1
    season = sonarr_conn.execute(
        "SELECT resolution, size_bytes FROM library_items WHERE item_type = 'season'").fetchone()
    assert tuple(season) == ("1080p", 1500000)


def test_a_changed_episode_rewrites_it_and_its_season_rollup_only(sonarr_conn):
    episodes, files = [_episode(i) for i in (1, 2, 3)], [_file(i) for i in (1, 2, 3)]
    _sync_sonarr(sonarr_conn, episodes, files)
    _reescrituras(sonarr_conn)

    files[2] = _file(3, size=900000)
    _sync_sonarr(sonarr_conn, episodes, files)

    assert _reescrituras(sonarr_conn) == {"episode": 1, "rollup": 1}
    assert sonarr_conn.execute(
        "SELECT size_bytes FROM library_items WHERE item_type = 'season'").fetchone()[0] == 1900000


def test_an_episode_sonarr_no_longer_lists_is_still_pruned(sonarr_conn):
    episodes, files = [_episode(i) for i in (1, 2, 3)], [_file(i) for i in (1, 2, 3)]
    _sync_sonarr(sonarr_conn, episodes, files)
    _sync_sonarr(sonarr_conn, episodes, files)

    _sync_sonarr(sonarr_conn, episodes[:2], files[:2])

    assert sonarr_conn.execute("SELECT COUNT(*) FROM library_items WHERE item_type = 'episode'").fetchone()[0] == 2


def _falla_en_el_capitulo(n: int):
    """episode_to_library_item that raises on its n-th call, after the earlier episodes were upserted."""
    from emuwarez_uploadrr.integrations import sonarr
    real = sonarr.episode_to_library_item
    llamadas = []

    def _convertir(*a, **k):
        llamadas.append(1)
        if len(llamadas) == n:
            raise RuntimeError("Sonarr caído")
        return real(*a, **k)

    return patch("emuwarez_uploadrr.integrations.sonarr.episode_to_library_item", side_effect=_convertir)


def test_a_series_failing_halfway_keeps_its_rows_and_leaves_no_open_transaction(sonarr_conn):
    from emuwarez_uploadrr.services.library import SincronizacionParcial
    episodes, files = [_episode(i) for i in (1, 2, 3)], [_file(i) for i in (1, 2, 3)]
    _sync_sonarr(sonarr_conn, episodes, files)

    # Episodes 1 and 2 come with new sizes and are upserted; episode 3 fails before its own upsert.
    nuevos = [_file(1, size=700000), _file(2, size=800000), _file(3)]
    with _falla_en_el_capitulo(3), pytest.raises(SincronizacionParcial):
        _sync_sonarr(sonarr_conn, episodes, nuevos)

    assert not sonarr_conn.in_transaction
    tamanos = sonarr_conn.execute(
        "SELECT size_bytes FROM library_items WHERE item_type = 'episode' ORDER BY episode_number").fetchall()
    assert [r[0] for r in tamanos] == [500000, 500000, 500000]  # the half-written series was rolled back
    assert sonarr_conn.execute(
        "SELECT size_bytes FROM library_items WHERE item_type = 'season'").fetchone()[0] == 1500000
    assert sonarr_conn.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 5
    assert len(_marcas(sonarr_conn)) == 1  # the failed series' branch still counts as seen


def test_a_series_failing_halfway_counts_only_its_committed_rows(sonarr_conn):
    """The rolled-back seasons and episodes are neither imported nor missing in the walk's counts."""
    from emuwarez_uploadrr.services.library import SincronizacionParcial
    episodes, files = [_episode(i) for i in (1, 2, 3)], [_file(i) for i in (1, 2, 3)]
    _sync_sonarr(sonarr_conn, episodes, files)

    sin_fichero = [{**e, "hasFile": False, "episodeFileId": 0} for e in episodes]
    with _falla_en_el_capitulo(3), pytest.raises(SincronizacionParcial) as error:
        _sync_sonarr(sonarr_conn, sin_fichero, [])

    assert (error.value.imported, error.value.missing) == (1, 0)  # the series row alone was committed


def test_seasons_and_episodes_are_committed_once_per_series(sonarr_conn, monkeypatch):
    """No transaction is left open across the next series' requests, and the episodes share one commit."""
    commits = []
    real = type(sonarr_conn).commit
    monkeypatch.setattr(type(sonarr_conn), "commit", lambda self: (commits.append(1), real(self))[1])
    episodes, files = [_episode(i) for i in range(1, 21)], [_file(i) for i in range(1, 21)]

    seen_open = []

    def _episodios(*_a, **_k):
        seen_open.append(sonarr_conn.in_transaction)
        return episodes

    _sync_sonarr(sonarr_conn, episodes, files, get_episodes=_episodios)

    assert seen_open == [False]  # nothing pending when Sonarr is asked for the episodes
    assert len(commits) < 20


def test_a_single_series_resync_failing_halfway_rolls_its_episodes_back(sonarr_conn):
    from emuwarez_uploadrr.services.library.resync import resync_single_item
    episodes, files = [_episode(i) for i in (1, 2, 3)], [_file(i) for i in (1, 2, 3)]
    _sync_sonarr(sonarr_conn, episodes, files)
    serie_id = sonarr_conn.execute("SELECT id FROM library_items WHERE item_type = 'series'").fetchone()[0]

    nuevos = [_file(1, size=700000), _file(2, size=800000), _file(3)]
    with (
        _falla_en_el_capitulo(3),
        patch("emuwarez_uploadrr.integrations.sonarr.get_series_by_id", return_value=_series()),
        patch("emuwarez_uploadrr.integrations.sonarr.get_episodes", return_value=episodes),
        patch("emuwarez_uploadrr.integrations.sonarr.get_episode_files", return_value=nuevos),
    ):
        resultado = resync_single_item(sonarr_conn, serie_id)

    assert resultado["ok"] is False
    assert not sonarr_conn.in_transaction
    tamanos = sonarr_conn.execute(
        "SELECT size_bytes FROM library_items WHERE item_type = 'episode' ORDER BY episode_number").fetchall()
    assert [r[0] for r in tamanos] == [500000, 500000, 500000]

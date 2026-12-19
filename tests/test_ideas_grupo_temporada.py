"""Ideas shows a season's release group, read from its episodes (the season row stores none)."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.services.library.panel import get_dashboard_recommendations
from emuwarez_uploadrr.web.api.dashboard import DashboardRecommendationItem


@pytest.fixture
def conn(isolated_db):
    c = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(c)
    return c


def _put(conn, title, item_type="movie", *, parent_id=None, status="Disponible", group=None, season=None,
         episode=None) -> int:
    return conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, parent_id,
               season_number, episode_number, release_group, emu_in_catalog, has_spanish_ok, updated_at)
           VALUES (?, ?, ?, 'Sin petición', 'N/A', ?, ?, ?, ?, 0, 1, CURRENT_TIMESTAMP)""",
        (item_type, title, status, parent_id, season, episode, group),
    ).lastrowid


def _season(conn, title, episodes) -> None:
    """`episodes`: (status, group) of each episode of season 1."""
    sid = _put(conn, title, "series", status="Disponible")
    season = _put(conn, f"{title} - Temporada 1", "season", parent_id=sid, season=1)
    for n, (status, group) in enumerate(episodes, 1):
        _put(conn, f"{title} - T1E{n}", "episode", parent_id=season, season=1, episode=n, status=status, group=group)


@pytest.fixture
def recs(conn):
    _put(conn, "Movie", group="GRUPO")
    _season(conn, "One", [("Disponible", "GRUPO"), ("Disponible", "GRUPO")])
    _season(conn, "Two", [("Disponible", "GRUPO"), ("Disponible", "OTRO")])
    _season(conn, "None", [("Disponible", None), ("Disponible", "")])
    _season(conn, "Half", [("Disponible", "GRUPO"), ("Disponible", None)])
    # Already uploaded to another tracker: still the copy (as in the library detail); a missing one is not.
    _season(conn, "Uploaded", [("Subido", "GRUPO"), ("Disponible", "GRUPO"), ("Faltante", "VIEJO")])
    conn.commit()
    return {r["title"]: r for r in get_dashboard_recommendations(conn, limit=0) if r["rec_group"] == 2}


def test_a_season_shows_the_group_its_episodes_share(recs):
    assert recs["One - Temporada 1"]["release_group"] == "GRUPO"
    assert recs["One - Temporada 1"]["release_groups"] == ["GRUPO"]


def test_an_uploaded_episode_counts_and_a_missing_one_does_not(recs):
    assert recs["Uploaded - Temporada 1"]["release_groups"] == ["GRUPO"]


def test_an_episode_without_group_leaves_no_single_group(recs):
    assert recs["Half - Temporada 1"]["release_groups"] == ["GRUPO"]
    assert recs["Half - Temporada 1"]["release_group"] is None


def test_a_season_with_several_groups_lists_them_all(recs):
    assert recs["Two - Temporada 1"]["release_group"] is None
    assert recs["Two - Temporada 1"]["release_groups"] == ["GRUPO", "OTRO"]


def test_a_season_without_groups_and_a_movie_keep_theirs(recs):
    assert recs["None - Temporada 1"]["release_groups"] == []
    assert recs["Movie"]["release_group"] == "GRUPO"
    assert recs["Movie"]["release_groups"] == ["GRUPO"]


def test_the_api_sends_the_groups(recs):
    item = DashboardRecommendationItem(
        **{k: recs["Two - Temporada 1"].get(k) for k in DashboardRecommendationItem.model_fields})
    assert item.release_groups == ["GRUPO", "OTRO"]


def test_a_missing_season_shows_no_group(conn):
    """Group 3 is something to request: the episodes you do have are not a copy to upload."""
    _season(conn, "Gap", [("Disponible", "GRUPO"), ("Faltante", None)])
    conn.execute("UPDATE library_items SET local_status = 'Parcial' WHERE item_type IN ('series', 'season')")
    conn.execute("""UPDATE library_items SET raw_json = '{"episode": {"monitored": 1, "airDateUtc": "2020-01-01T00:00:00Z",
                    "title": "Pilot"}}' WHERE item_type = 'episode' AND local_status = 'Faltante'""")
    conn.commit()
    missing = [r for r in get_dashboard_recommendations(conn, limit=0) if r["rec_group"] == 3]
    assert missing, "the fixture should give a missing row"
    assert all(r["release_groups"] == [] and r["release_group"] is None for r in missing)


def _request_for(conn, scope, special=None):
    from emuwarez_uploadrr.models import RequestItem
    from emuwarez_uploadrr.services.requests import match_all_requests, upsert_request
    serie = conn.execute("INSERT INTO library_items(item_type,title,local_status,tmdb_id) "
                         "VALUES ('series','Serie','Disponible','88')").lastrowid
    season = conn.execute(
        "INSERT INTO library_items(item_type,title,local_status,parent_id,season_number,tmdb_id,has_spanish_ok,"
        "file_exists) VALUES ('season','T1','Disponible',?,1,'88',1,1)", (serie,)).lastrowid
    for n in (1, 2):
        conn.execute("INSERT INTO library_items(item_type,title,local_status,parent_id,season_number,episode_number,"
                     "resolution,source,file_exists,release_group) "
                     "VALUES ('episode','E','Disponible',?,1,?,'1080p','WEB-DL',1,'GRUPO')", (season, n))
    if special:
        zero = conn.execute(
            "INSERT INTO library_items(item_type,title,local_status,parent_id,season_number,tmdb_id,has_spanish_ok,"
            "file_exists) VALUES ('season','T0','Disponible',?,0,'88',1,1)", (serie,)).lastrowid
        conn.execute("INSERT INTO library_items(item_type,title,local_status,parent_id,season_number,episode_number,"
                     "resolution,source,file_exists,release_group) "
                     "VALUES ('episode','S','Disponible',?,0,1,'1080p','WEB-DL',1,?)", (zero, special))
    conn.commit()
    extra = {"req_scope": "season", "req_season": 1} if scope == "season" else {}
    upsert_request(conn, RequestItem(id=None, emu_id="p1", title="Serie", category="Series", tmdb_id="88", **extra))
    match_all_requests(conn)
    return [r for r in get_dashboard_recommendations(conn, limit=0) if r["rec_group"] == 1]


@pytest.mark.parametrize("scope", ["season", "series"])
def test_a_request_row_shows_its_copys_group(conn, scope):
    rows = _request_for(conn, scope)
    assert rows, "the fixture should give a request row"
    assert [(r["release_group"], r["release_groups"]) for r in rows] == [("GRUPO", ["GRUPO"])]


@pytest.mark.parametrize("ignore, expected", [(True, ("GRUPO", ["GRUPO"])), (False, (None, ["ESPECIAL", "GRUPO"]))])
def test_a_series_request_follows_the_ignore_specials_setting(conn, ignore, expected):
    from emuwarez_uploadrr.services.settings import escribir_ajuste
    escribir_ajuste(conn, "series_ignore_specials", ignore)
    rows = _request_for(conn, "series", special="ESPECIAL")
    assert rows, "the fixture should give a request row"
    assert [(r["release_group"], r["release_groups"]) for r in rows] == [expected]

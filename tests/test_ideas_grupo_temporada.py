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


def test_capped_recommendations_only_decorate_selected_candidates(conn):
    requested_series = _put(conn, "Requested series", "series")
    requested_season = _put(conn, "Requested season", "season", parent_id=requested_series, season=1)
    _put(conn, "Requested episode", "episode", parent_id=requested_season, season=1, episode=1, group="GRUPO")
    requested_movie = _put(conn, "Requested movie")
    for lib_id, scope, season in ((requested_series, "season", 1), (requested_movie, "movie", None)):
        req_id = conn.execute(
            "INSERT INTO request_items (emu_id, title, req_scope, req_season, points, created_at) "
            "VALUES (?, 'Request', ?, ?, 10, '2020-01-01')", (str(lib_id), scope, season),
        ).lastrowid
        conn.execute("INSERT INTO request_matches (request_item_id, library_item_id, status, confidence) "
                     "VALUES (?, ?, 'Compatible', 1)", (req_id, lib_id))

    missing_episode = '{"episode":{"monitored":1,"airDateUtc":"2020-01-01T00:00:00Z","title":"Pilot"}}'
    season_ids = {}
    for group in (2, 3, 4):
        for n in range(4):
            title = f"Show {group}-{n}"
            series_id = _put(conn, title, "series")
            season_id = _put(conn, title, "season", parent_id=series_id, season=1,
                             status="Parcial" if group == 3 else "Disponible")
            season_ids[group, n] = season_id
            # Same timestamp within each group: the capped result must keep the original tie order.
            conn.execute("UPDATE library_items SET added_at = '2020-01-01' WHERE id = ?", (season_id,))
            if group == 4:
                conn.execute("UPDATE library_items SET emu_in_catalog = 1, video_codec = 'HEVC', emu_aportes = ? "
                             "WHERE id = ?", ('[{"dim":"codec","detail":"HEVC"}]', season_id))
            for episode in (1, 2):
                missing = group == 3 and (episode == 1 or n == 1)
                eid = _put(conn, title, "episode", parent_id=season_id, season=1, episode=episode,
                           status="Faltante" if missing else "Disponible", group=None if missing else "GRUPO")
                conn.execute("UPDATE library_items SET size_bytes = ?, raw_json = ? WHERE id = ?",
                             (None if missing else 100 * episode, missing_episode if missing else None, eid))
    conn.commit()

    def recommendations(limit):
        queries = []
        totals = {}
        conn.set_trace_callback(queries.append)
        try:
            rows = get_dashboard_recommendations(conn, limit=limit, totals=totals)
        finally:
            conn.set_trace_callback(None)
        lookups = tuple(sum(query.lstrip().startswith(prefix) for query in queries) for prefix in (
            "SELECT title, year, item_type, parent_id FROM library_items", "SELECT SUM(size_bytes) AS s",
            "SELECT episode_number FROM library_items",
        ))
        assert totals == {2: 4, 3: 4, 4: 4}
        return rows, lookups

    full, full_lookups = recommendations(0)
    assert full_lookups == (12, 12, 3)
    assert [(r["id"], r["library_target_id"]) for r in full if r["rec_group"] == 1] == [
        (requested_movie, requested_movie), (requested_series, requested_season),
    ]
    groups = {g: [r for r in full if r["rec_group"] == g] for g in (1, 2, 3, 4)}
    by_id = {r["id"]: r for r in full}
    one_missing = by_id[season_ids[3, 0]]
    two_missing = by_id[season_ids[3, 1]]
    assert one_missing["content_name"].endswith("S01E01") and one_missing["size_bytes"] == 200
    assert not two_missing["content_name"].endswith("S01E01") and two_missing["size_bytes"] is None
    assert by_id[season_ids[4, 0]]["rec_aportes"] == [{"dim": "codec", "detail": "HEVC"}]

    capped, capped_lookups = recommendations(7)
    assert capped == groups[1] + groups[2][:2] + groups[3][:2] + groups[4][:1]
    one_missing_ids = {season_ids[3, n] for n in (0, 2, 3)}
    assert capped_lookups == (5, 5, sum(r["id"] in one_missing_ids for r in capped))
    requests_only, requests_only_lookups = recommendations(1)
    assert requests_only == groups[1][:1] and requests_only_lookups == (0, 0, 0)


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

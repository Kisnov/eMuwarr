"""Automatic requests: which missing movies and seasons are due, and their settings."""
from __future__ import annotations

import datetime as dt
import json

import pytest

from emuwarez_uploadrr.database import set_state
from emuwarez_uploadrr.services import auto_requests
from emuwarez_uploadrr.services.emu_catalog import SYNC_COMPLETED_STATE_KEY
from emuwarez_uploadrr.services.requests import SYNC_COMPLETA_KEY
from emuwarez_uploadrr.services.settings import set_setting_canonical
from emuwarez_uploadrr.services.trackers import EMU, LT, NOBS, TRACKERS

NOW = dt.datetime(2026, 12, 18, 12, 0, tzinfo=dt.timezone.utc)


def _ago(days: float) -> str:
    return (NOW - dt.timedelta(days=days)).isoformat()


@pytest.fixture
def conn(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    c = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(c)
    _read_everything(c, EMU)
    return c


@pytest.fixture
def emu_key(conn):
    """eMuwarez's requests are read: it can be chosen."""
    set_setting_canonical(conn, "emu.api_key", "key")
    conn.commit()


def _read_everything(c, tracker):
    """The tracker's catalog and its open requests, read once completely."""
    set_state(c, SYNC_COMPLETED_STATE_KEY if tracker is EMU else f"{SYNC_COMPLETED_STATE_KEY}.{tracker.id}",
              NOW.isoformat())
    set_state(c, SYNC_COMPLETA_KEY if tracker is EMU else f"{SYNC_COMPLETA_KEY}.{tracker.id}", "1")
    c.commit()
    return c


def _row(conn, item_type, title, **cols):
    fields = {"local_status": "Faltante", **cols}
    if isinstance(fields.get("raw_json"), dict):
        fields["raw_json"] = json.dumps(fields["raw_json"])
    item_id = conn.execute(
        f"INSERT INTO library_items(item_type, title, {','.join(fields)}) VALUES (?, ?, {','.join('?' * len(fields))})",
        (item_type, title, *fields.values())).lastrowid
    conn.commit()
    return item_id


def _movie(conn, title="Film", *, missing_days=10, status="released", monitored=True, **cols):
    raw = {"monitored": monitored, "status": status, **cols.pop("raw", {})}
    return _row(conn, "movie", title, year=2024, tmdb_id=cols.pop("tmdb_id", "100"), imdb_id="tt0000100",
                missing_since=_ago(missing_days), raw_json=raw, **cols)


def _season(conn, *, number=1, missing_days=30, aired_days=(20, 15), series_monitored=True, unaired=False,
            local_status="Faltante"):
    series = _row(conn, "series", "Show", year=2020, tmdb_id="500", tvdb_id="600", local_status="Faltante",
                  raw_json={"added": _ago(100), "monitored": series_monitored})
    season = _row(conn, "season", f"Show - Temporada {number}", parent_id=series, season_number=number,
                  tmdb_id="500", tvdb_id="600", missing_since=_ago(missing_days), local_status=local_status)
    for n, days in enumerate(aired_days, 1):
        _row(conn, "episode", f"E{n}", parent_id=season, season_number=number, episode_number=n,
             raw_json={"episode": {"monitored": True, "airDateUtc": _ago(days), "title": f"E{n}"}})
    if unaired:
        _row(conn, "episode", "TBA", parent_id=season, season_number=number, episode_number=99,
             raw_json={"episode": {"monitored": True, "airDateUtc": None, "title": "TBA"}})
    return season


def _find(conn, **config):
    return auto_requests.find_candidates(conn, {**auto_requests.DEFAULTS, **config}, now=NOW)


def _ids(result, key="candidates"):
    return [c["library_item_id"] for c in result[key]]


def test_a_movie_missing_for_longer_than_the_days_is_due(conn):
    due = _movie(conn, "Old", missing_days=8)
    recent = _movie(conn, "New", missing_days=3, tmdb_id="101")
    result = _find(conn, days=7)
    assert _ids(result) == [due]
    assert _ids(result, "waiting") == [recent]
    assert result["waiting"][0]["due_at"] == (NOW - dt.timedelta(days=3) + dt.timedelta(days=7)).isoformat()
    assert result["candidates"][0]["name"] == "Old (2024)"
    assert result["candidates"][0]["days_waiting"] == 8


def test_the_wait_counts_from_the_release_when_it_came_out_after_it_went_missing(conn):
    """Added long ago while announced, out digitally two days ago: it was not findable before."""
    _movie(conn, missing_days=200, raw={"digitalRelease": _ago(2), "physicalRelease": _ago(-30)})
    result = _find(conn, days=7)
    assert result["candidates"] == []
    assert result["waiting"][0]["days_waiting"] == 2


def test_unmonitored_unreleased_or_found_movies_are_left_out(conn):
    _movie(conn, "Unmonitored", monitored=False)
    _movie(conn, "Announced", status="announced", tmdb_id="101")
    _movie(conn, "Downloading", local_status="Descargando", tmdb_id="102")
    assert _find(conn)["candidates"] == []


def test_what_the_tracker_already_has_is_not_requested_unless_the_wanted_variant_is_missing(conn):
    _movie(conn)
    conn.execute("INSERT INTO emu_catalog (tracker, torrent_id, category, tmdb_id, resolution, source, name) "
                 "VALUES ('emu', 't1', 'Películas', '100', '1080p', 'WEB-DL', 'Film (2024) 1080p WEB-DL')")
    conn.commit()
    assert _find(conn)["candidates"] == []
    assert _find(conn, resolution="1080p", type="WEB-DL")["candidates"] == []
    assert len(_find(conn, resolution="2160p")["candidates"]) == 1


def test_a_better_copy_on_the_tracker_covers_the_wanted_variant(conn):
    """A 2160p Remux there already covers a wanted 1080p Encode: nobody asks for the worse copy."""
    _movie(conn)
    conn.execute("INSERT INTO emu_catalog (tracker, torrent_id, category, tmdb_id, resolution, source, name) "
                 "VALUES ('emu', 't1', 'Películas', '100', '2160p', 'Remux', 'Film (2024) 2160p Remux')")
    conn.commit()
    assert _find(conn, resolution="1080p", type="Encode")["candidates"] == []
    assert _find(conn, resolution="2160p", type="Remux")["candidates"] == []
    assert len(_find(conn, resolution="4320p")["candidates"]) == 1


def test_an_open_request_on_that_tracker_is_not_requested_again(conn):
    _movie(conn)
    conn.execute("INSERT INTO request_items (tracker, emu_id, title, tmdb_id, category) "
                 "VALUES ('emu', '9', 'Film', '100', 'Películas')")
    conn.commit()
    assert _find(conn)["candidates"] == []
    _read_everything(conn, NOBS)
    assert len(_find(conn, tracker=NOBS.id)["candidates"]) == 1


def test_a_request_filled_since_the_last_full_read_is_not_open(conn):
    _movie(conn)
    conn.execute("INSERT INTO request_items (tracker, emu_id, title, tmdb_id, category, emu_status) "
                 "VALUES ('emu', '9', 'Film', '100', 'Películas', 'filled')")
    conn.commit()
    assert len(_find(conn)["candidates"]) == 1


def test_without_one_complete_read_of_the_trackers_requests_nothing_is_proposed(conn):
    """It could already have a request for it: a second one would spend another bounty."""
    _movie(conn)
    set_state(conn, f"{SYNC_COMPLETED_STATE_KEY}.{NOBS.id}", NOW.isoformat())
    conn.commit()
    result = _find(conn, tracker=NOBS.id)
    assert result["blocked"] == "requests_not_read" and result["candidates"] == []


def test_a_request_without_a_category_counts_only_with_an_id_that_cannot_overlap(conn):
    """Movie 500 is not series 500: without a category only IMDb or TVDB can say it's the same."""
    _season(conn)
    conn.execute("INSERT INTO request_items (tracker, emu_id, title, tmdb_id) VALUES ('emu', '9', 'Film', '500')")
    conn.commit()
    assert len(_find(conn, days=1)["candidates"]) == 1
    conn.execute("INSERT INTO request_items (tracker, emu_id, title, tvdb_id) VALUES ('emu', '10', 'Show', '600')")
    conn.commit()
    assert _find(conn, days=1)["candidates"] == []


def test_without_the_trackers_catalog_nothing_is_proposed(conn):
    _movie(conn)
    result = _find(conn, tracker=NOBS.id)
    assert result["blocked"] == "catalog_not_read"
    assert result["candidates"] == []


def test_a_finished_season_with_no_file_is_due_from_its_last_episode(conn):
    season = _season(conn, missing_days=30, aired_days=(20, 5))
    result = _find(conn, days=7)
    assert _ids(result, "waiting") == [season]
    assert result["waiting"][0]["days_waiting"] == 5
    assert _ids(_find(conn, days=3)) == [season]
    assert result["waiting"][0]["name"] == "Show (2020) - Temporada 1"


def test_a_season_already_missing_at_the_first_read_counts_from_its_last_episode(conn):
    """A new install reads a season that ended weeks ago: the wait doesn't start again from that read."""
    season = _season(conn, missing_days=1, aired_days=(30, 20))
    conn.execute("UPDATE library_items SET added_at = missing_since WHERE id = ?", (season,))
    conn.commit()
    result = _find(conn, days=7)
    assert _ids(result) == [season]
    assert result["candidates"][0]["days_waiting"] == 20


def test_a_movie_that_lost_its_file_counts_from_then(conn):
    movie = _movie(conn, missing_days=2, added_at=_ago(300), raw={"added": _ago(300)})
    assert _ids(_find(conn, days=7), "waiting") == [movie]
    first_read = _movie(conn, "Other", tmdb_id="101", missing_days=2, added_at=_ago(2), raw={"added": _ago(300)})
    assert _ids(_find(conn, days=7)) == [first_read]
    # Lost a minute after the first read: still counts from then, not from Radarr's date.
    lost_soon = _movie(conn, "Soon", tmdb_id="102", missing_days=2, added_at=_ago(2.001), raw={"added": _ago(300)})
    waiting = _find(conn, days=7)["waiting"]
    assert [w["library_item_id"] for w in waiting] == [movie, lost_soon]
    assert waiting[1]["days_waiting"] == 2


def test_a_series_request_in_a_mixed_category_covers_the_season_by_its_tvdb_id(conn):
    """LT's «Anime» takes movies and series: the TVDB id says it is this series."""
    _read_everything(conn, LT)
    _season(conn)
    conn.execute("INSERT INTO request_items (tracker, emu_id, title, tmdb_id, tvdb_id, category) "
                 "VALUES (?, '9', 'Show', '500', '600', 'Anime')", (LT.id,))
    conn.commit()
    assert _find(conn, tracker=LT.id, days=1)["candidates"] == []


def test_a_documentary_request_needs_an_id_that_cannot_overlap(conn):
    """Documentales holds movies and series: its TMDb id alone can't say which."""
    _movie(conn, tmdb_id="500")
    conn.execute("INSERT INTO request_items (tracker, emu_id, title, tmdb_id, category) "
                 "VALUES ('emu', '9', 'Show', '500', 'Documentales')")
    conn.commit()
    assert len(_find(conn, days=1)["candidates"]) == 1
    conn.execute("UPDATE request_items SET imdb_id = 'tt0000100' WHERE emu_id = '9'")
    conn.commit()
    assert _find(conn, days=1)["candidates"] == []


@pytest.mark.parametrize("kwargs", [
    {"unaired": True},
    {"series_monitored": False},
    {"local_status": "Parcial"},
    {"number": 0},
])
def test_seasons_still_airing_unmonitored_partial_or_specials_are_left_out(conn, kwargs):
    _season(conn, **kwargs)
    assert _find(conn, days=1)["candidates"] == []


def test_a_request_for_the_whole_series_covers_its_seasons(conn):
    _season(conn)
    conn.execute("INSERT INTO request_items (tracker, emu_id, title, tvdb_id, category) "
                 "VALUES ('emu', '9', 'Show', '600', 'Series')")
    conn.commit()
    assert _find(conn, days=1)["candidates"] == []


def test_a_movie_request_with_the_same_tmdb_id_does_not_cover_a_season(conn):
    """TMDb ids of movies and series overlap: movie 500 is not series 500."""
    _season(conn)
    conn.execute("INSERT INTO request_items (tracker, emu_id, title, tmdb_id, category) "
                 "VALUES ('emu', '9', 'Other film', '500', 'Películas')")
    conn.commit()
    assert len(_find(conn, days=1)["candidates"]) == 1


def test_seasons_and_movies_can_be_turned_off_and_movie_only_trackers_skip_seasons(conn):
    _movie(conn)
    _season(conn)
    assert {c["item_type"] for c in _find(conn, days=1)["candidates"]} == {"movie", "season"}
    assert {c["item_type"] for c in _find(conn, days=1, seasons=False)["candidates"]} == {"movie"}
    assert {c["item_type"] for c in _find(conn, days=1, movies=False)["candidates"]} == {"season"}


def test_the_create_link_fills_what_unit3d_takes_from_the_url(conn):
    _movie(conn, "Film & Co")
    url = _find(conn)["candidates"][0]["create_url"]
    assert url == (f"{EMU.url}/requests/create?category_id=1&title=Film%2520%2526%2520Co%2520%25282024%2529"
                   "&imdb=0000100&tmdb_movie_id=100")
    _season(conn, aired_days=(20,))
    season = [c for c in _find(conn)["candidates"] if c["item_type"] == "season"][0]
    assert "category_id=2&" in season["create_url"]
    assert "tmdb_tv_id=500" in season["create_url"] and "tvdb=600" in season["create_url"]


# --- Settings ----------------------------------------------------------------

def test_settings_default_to_1080p_any_type_and_1000_bonus(conn, emu_key):
    config = auto_requests.read_config(conn)
    assert (config["days"], config["bounty"], config["type"], config["resolution"]) == (7, 1000, "", "1080p")
    auto_requests.save_config(conn, {"resolution": ""})
    assert auto_requests.read_config(conn)["resolution"] == ""  # «any» stays any once chosen


def test_settings_keep_what_is_saved_and_reject_what_does_not_fit(conn, emu_key):
    auto_requests.save_config(conn, {"seasons": False, "days": 14, "resolution": " 1080p "})
    assert auto_requests.read_config(conn) == {**auto_requests.DEFAULTS, "seasons": False, "days": 14,
                                               "resolution": "1080p"}
    for bad in ({"type": "WEBRip"}, {"days": 0}, {"bounty": 99}, {"tracker": "nope"}, {"days": True}, {"unknown": 1}):
        with pytest.raises(auto_requests.ConfigError):
            auto_requests.save_config(conn, bad)
    assert auto_requests.read_config(conn)["days"] == 14


def test_the_api_reads_and_saves_the_settings_and_lists_candidates(client, auth_headers):
    from emuwarez_uploadrr.database import db
    with db() as conn:
        set_setting_canonical(conn, "emu.api_key", "key")
        conn.commit()
    assert client.get("/api/requests/auto/config", headers=auth_headers).json()["bounty"] == 1000
    saved = client.put("/api/requests/auto/config", json={"bounty": 2500}, headers=auth_headers)
    assert saved.status_code == 200 and saved.json()["bounty"] == 2500
    bad = client.put("/api/requests/auto/config", json={"bounty": 10}, headers=auth_headers)
    assert bad.status_code == 422 and bad.json()["detail"] == "La recompensa mínima es de 100 de bonus."
    no_key = client.put("/api/requests/auto/config", json={"tracker": NOBS.id}, headers=auth_headers)
    assert no_key.status_code == 422 and no_key.json()["detail"].startswith("Elige un tracker con su clave")
    trackers = client.get("/api/requests/auto/trackers", headers=auth_headers).json()
    assert [t["id"] for t in trackers] == [EMU.id]
    assert "WEB-DL" in trackers[0]["types"] and "1080p" in trackers[0]["resolutions"]
    listed = client.get("/api/requests/auto/candidates", headers=auth_headers).json()
    assert listed["tracker"] == EMU.id and listed["blocked"] == "catalog_not_read"


def test_a_saved_type_the_tracker_does_not_have_reads_as_any(conn):
    set_setting_canonical(conn, NOBS.clave("api_key"), "key")
    set_setting_canonical(conn, auto_requests.SETTING_KEY, json.dumps({"tracker": NOBS.id, "type": "WEBRIP"}))
    assert auto_requests.read_config(conn)["type"] == ""


def test_only_a_tracker_the_app_reads_can_be_chosen(conn):
    """Without its key the app never reads its catalog or requests: back to eMuwarez."""
    with pytest.raises(auto_requests.ConfigError):
        auto_requests.save_config(conn, {"tracker": NOBS.id})
    set_setting_canonical(conn, NOBS.clave("api_key"), "key")
    assert auto_requests.save_config(conn, {"tracker": NOBS.id})["tracker"] == NOBS.id
    set_setting_canonical(conn, NOBS.clave("api_key"), "")
    assert auto_requests.read_config(conn)["tracker"] == EMU.id


def test_a_tracker_without_a_requests_api_is_neither_offered_nor_saved(conn, client, auth_headers):
    """Its open requests can't be read, so the list would wait for them forever."""
    without_api = TRACKERS["oe"]
    assert not without_api.has_requests_api
    for tracker in (EMU, NOBS, without_api):
        set_setting_canonical(conn, tracker.clave("api_key"), "key")
    conn.commit()
    trackers = client.get("/api/requests/auto/trackers", headers=auth_headers).json()
    assert [t["id"] for t in trackers] == [EMU.id, NOBS.id]
    refused = client.put("/api/requests/auto/config", json={"tracker": without_api.id}, headers=auth_headers)
    assert refused.status_code == 422
    assert refused.json()["detail"] == ("Ese tracker no da sus peticiones por la API, así que no se sabe qué hay ya "
                                        "pedido: elige otro.")
    # One saved by an earlier version reads as eMuwarez.
    set_setting_canonical(conn, auto_requests.SETTING_KEY, json.dumps({"tracker": without_api.id}))
    assert auto_requests.read_config(conn)["tracker"] == EMU.id


def test_a_movie_whose_release_dates_are_all_still_to_come_is_not_listed(conn):
    """Radarr can say `released` from the cinema date alone; digital and physical are still ahead."""
    _movie(conn, missing_days=60, raw={"digitalRelease": _ago(-10), "physicalRelease": _ago(-40)})
    result = _find(conn, days=7)
    assert result["candidates"] == [] and result["waiting"] == []


def test_a_season_with_an_episode_already_downloading_is_not_listed(conn):
    season = _season(conn)
    conn.execute("UPDATE library_items SET local_status = 'Descargando' WHERE parent_id = ? AND episode_number = 1",
                 (season,))
    conn.commit()
    assert _find(conn, days=1)["candidates"] == []

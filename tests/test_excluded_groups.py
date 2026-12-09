"""Copies from other trackers' groups that forbid re-uploading: hidden from the library, never recommended."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.services.library import TOP_LEVEL_PARENT_FILTER, count_library, list_library, list_library_agrupada
from emuwarez_uploadrr.services.library.panel import get_dashboard_recommendations, get_dashboard_summary
from emuwarez_uploadrr.services.settings import escribir_ajuste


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


def _series(conn, title, episodes) -> int:
    """`episodes`: (status, group) of each episode of season 1."""
    sid = _put(conn, title, "series", status="Parcial")
    season = _put(conn, f"{title} - Temporada 1", "season", parent_id=sid, season=1)
    for n, (status, group) in enumerate(episodes, 1):
        _put(conn, f"{title} - T1E{n}", "episode", parent_id=season, season=1, episode=n, status=status, group=group)
    return sid


@pytest.fixture
def library(conn):
    _put(conn, "Own Movie", group="GRUPO")
    _put(conn, "Other Tracker Movie", group="TlD")
    _put(conn, "No Group Movie")
    _series(conn, "All Excluded", [("Disponible", "HDZ"), ("Faltante", None)])
    _series(conn, "Mixed", [("Disponible", "HDZ"), ("Disponible", "GRUPO")])
    conn.commit()
    return conn


def _titles(rows):
    return sorted(r["title"] for r in rows)


def test_the_library_hides_copies_from_excluded_groups(library):
    rows = list_library(library, parent_id=TOP_LEVEL_PARENT_FILTER, limit=-1)
    assert _titles(rows) == ["Mixed", "No Group Movie", "Own Movie"]
    assert count_library(library, parent_id=TOP_LEVEL_PARENT_FILTER) == 3


def test_a_hidden_series_does_not_come_back_through_its_missing_episodes(library):
    rows, total = list_library_agrupada(library, status="Faltante", limit=-1)
    assert (_titles(rows), total) == ([], 0)


def test_with_the_filter_off_the_library_shows_everything(library):
    escribir_ajuste(library, "requests_exclude_groups", False)
    library.commit()
    rows = list_library(library, parent_id=TOP_LEVEL_PARENT_FILTER, limit=-1)
    assert len(rows) == 5


def test_the_panel_never_recommends_copies_from_excluded_groups(library):
    recommended = {r["title"] for r in get_dashboard_recommendations(library) if r["rec_group"] == 2}
    # The Mixed season carries an HDZ episode: its pack can't be uploaded.
    assert recommended == {"Own Movie", "No Group Movie"}
    summary = get_dashboard_summary(library)
    assert (summary["unique_movies"], summary["unique_seasons"]) == (2, 0)


def test_requests_are_re_matched_once_on_the_first_boot_with_the_filter(isolated_db, monkeypatch):
    from emuwarez_uploadrr.web import app
    calls = []
    monkeypatch.setenv("CONFIG_DIR", str(isolated_db))
    monkeypatch.setattr("emuwarez_uploadrr.services.requests.rematch_in_background", lambda: calls.append(1))
    app._rematch_for_excluded_groups()
    app._rematch_for_excluded_groups()
    assert calls == [1]

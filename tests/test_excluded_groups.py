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


@pytest.mark.parametrize("setting,group", [("Ñteam", "ÑTEAM"), ("ÑTEAM", "ñteam"), ("ñteam", "ÑTEAM"), ("ñáteam", "ÑáTEAM"), ("ÑÁTEAM", "ñÁteam"), ("Straße", "Straße"), ("ẞTEAM", "ẞTEAM")])
def test_a_non_ascii_excluded_group_is_hidden(conn, setting, group):
    _put(conn, "Ñ Movie", group=group)
    escribir_ajuste(conn, "requests_excluded_groups", setting)
    conn.commit()
    assert list_library(conn, parent_id=TOP_LEVEL_PARENT_FILTER, limit=-1) == []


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


def _stale_compatible_request(conn):
    """A request matched Compatible to a TLD copy before the filter existed."""
    _put(conn, "Dune", group="TLD")
    conn.execute("UPDATE library_items SET tmdb_id = 'd1', nomenclature_status = 'Correcta', "
                 "prepared_path = '/data/prepared/dune.mkv' WHERE title = 'Dune'")
    conn.execute("INSERT INTO request_items (emu_id, title, category, emu_status, tmdb_id, updated_at) "
                 "VALUES ('emu-1', 'Dune', 'Pelicula', 'unfilled', 'd1', CURRENT_TIMESTAMP)")
    escribir_ajuste(conn, "requests_exclude_groups", False)
    conn.commit()
    from emuwarez_uploadrr.services.requests import match_all_requests
    match_all_requests(conn)
    escribir_ajuste(conn, "requests_exclude_groups", True)
    conn.commit()


def _match_status(conn):
    return conn.execute("SELECT status FROM request_matches").fetchone()["status"]


def test_the_first_boot_re_matches_requests_saved_before_the_filter(conn, monkeypatch, isolated_db):
    from emuwarez_uploadrr.database import get_state
    from emuwarez_uploadrr.web import app
    monkeypatch.setenv("CONFIG_DIR", str(isolated_db))
    _stale_compatible_request(conn)
    assert _match_status(conn) == "Compatible"
    app._rematch_for_excluded_groups().join()
    assert _match_status(conn) == "Parcial"
    assert get_state(conn, "excluded_groups_rematched") == "1"
    assert app._rematch_for_excluded_groups() is None


def test_a_restore_waits_for_the_re_match(conn, monkeypatch, isolated_db):
    from emuwarez_uploadrr.services import backup_service, requests
    monkeypatch.setenv("CONFIG_DIR", str(isolated_db))
    _stale_compatible_request(conn)
    archive = backup_service.create_config_backup()["archive_path"]
    during = []

    def restore(_conn):
        during.append(backup_service.restore_config_backup(
            archive, dry_run=False, apply=True, confirmation=backup_service.RESTORE_CONFIRMATION))

    monkeypatch.setattr(requests, "_cruzar_todas", restore)
    requests.rematch_in_background().join()
    assert during[0]["ok"] is False and during[0]["en_marcha"] is True
    assert backup_service._rechazo_por_trabajo_en_marcha(isolated_db) is None


def test_a_restore_sees_the_re_match_before_its_thread_runs(conn, monkeypatch, isolated_db):
    import threading

    from emuwarez_uploadrr.services import backup_service, requests
    before = []

    def start(_thread):
        before.append(backup_service._background_writers)
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", start)
    with pytest.raises(RuntimeError):
        requests.rematch_in_background()
    assert before == [1] and backup_service._background_writers == 0


def test_a_failed_boot_re_match_is_retried_on_the_next_boot(conn, monkeypatch, isolated_db):
    from emuwarez_uploadrr.database import get_state
    from emuwarez_uploadrr.services import requests
    from emuwarez_uploadrr.web import app
    monkeypatch.setenv("CONFIG_DIR", str(isolated_db))
    _stale_compatible_request(conn)

    def fail(_conn):
        raise RuntimeError("boom")

    monkeypatch.setattr(requests, "_cruzar_todas", fail)
    app._rematch_for_excluded_groups().join()
    assert get_state(conn, "excluded_groups_rematched") is None
    monkeypatch.undo()
    monkeypatch.setenv("CONFIG_DIR", str(isolated_db))
    app._rematch_for_excluded_groups().join()
    assert _match_status(conn) == "Parcial"


def test_a_boot_whose_readiness_fails_is_retried(conn, monkeypatch, isolated_db):
    from emuwarez_uploadrr.database import get_state
    from emuwarez_uploadrr.services import requests
    from emuwarez_uploadrr.web import app
    monkeypatch.setenv("CONFIG_DIR", str(isolated_db))
    _stale_compatible_request(conn)
    monkeypatch.setattr(requests, "_preparar_peticiones", lambda _conn: None)
    app._rematch_for_excluded_groups().join()
    assert get_state(conn, "excluded_groups_rematched") is None
    monkeypatch.undo()
    monkeypatch.setenv("CONFIG_DIR", str(isolated_db))
    app._rematch_for_excluded_groups().join()
    assert get_state(conn, "excluded_groups_rematched") == "1"
    assert conn.execute("SELECT readiness_status FROM request_items").fetchone()[0] == "excluded_group"

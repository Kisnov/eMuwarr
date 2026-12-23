"""Data that a migration moves or cleans, not only the tables it leaves."""
from __future__ import annotations

import sqlite3

import pytest

from emuwarez_uploadrr import database
from emuwarez_uploadrr.database import SCHEMA_VERSION, connect, db_path, init_db, olvidar_esquema, set_state


@pytest.fixture(autouse=True)
def _clean_schema_cache():
    olvidar_esquema()
    yield
    olvidar_esquema()


@pytest.fixture
def conn(isolated_db):
    conn = connect(db_path())
    init_db(conn)
    yield conn
    conn.close()


def _upgrade_from(conn, version: int) -> None:
    """Run the whole cascade again as if the database came from `version`."""
    set_state(conn, "schema_version", str(version))
    conn.commit()
    olvidar_esquema()
    init_db(conn)
    conn.commit()


def _setting(conn, key: str):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def _set(conn, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO settings (key, value, is_secret) VALUES (?, ?, 0)", (key, value))


@pytest.mark.parametrize("port, url", [("8090", "http://nas.local:8090"), ("no-es-un-puerto", "http://nas.local")])
def test_upgrading_moves_the_qbittorrent_port_into_its_url(conn, port, url):
    _set(conn, "qbit.url", "http://nas.local")
    _set(conn, "qbit.port", port)
    _upgrade_from(conn, SCHEMA_VERSION - 1)
    assert _setting(conn, "qbit.url") == url
    assert _setting(conn, "qbit.port") is None


def test_the_default_settings_are_not_marked_as_secret(conn):
    rows = conn.execute("SELECT key, is_secret FROM settings WHERE key IN "
                        "('default_release_tag', 'provider_priority_order', 'tmdb_watch_region')").fetchall()
    assert {r["key"]: r["is_secret"] for r in rows} == {
        "default_release_tag": 0, "provider_priority_order": 0, "tmdb_watch_region": 0}


@pytest.mark.parametrize("version, events", [(48, "upload_completed,request_new_ready"), (49, "upload_completed")])
def test_a_new_notice_is_turned_on_once_and_not_again(conn, version, events):
    """Whoever removed it after schema 49 doesn't get it back at the next upgrade."""
    _set(conn, "notify.ui.events", "upload_completed")
    _upgrade_from(conn, version)
    assert [e for e in _setting(conn, "notify.ui.events").split(",") if e in ("upload_completed", "request_new_ready")] \
        == events.split(",")


def _with_seerr(conn) -> None:
    """`instances` as it was while Seerr was a type of instance, with one row of each and Seerr's scheduled task."""
    conn.execute("DROP TABLE instances")
    conn.execute("""CREATE TABLE instances (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        type TEXT NOT NULL CHECK(type IN ('radarr','sonarr','seerr')),
        name TEXT NOT NULL, url TEXT NOT NULL, api_key TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1, is_4k INTEGER NOT NULL DEFAULT 0, is_anime INTEGER NOT NULL DEFAULT 0,
        last_test_status TEXT, last_test_at TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(type, name))""")
    conn.execute("INSERT INTO instances (type, name, url, api_key) VALUES ('radarr', 'Pelis', 'http://r', 'k'), "
                 "('seerr', 'Seerr', 'http://s', 'k')")
    conn.execute("INSERT INTO scheduled_tasks (task_key, name, description, interval_minutes, min_interval_minutes) "
                 "VALUES ('seerr_requests_sync', 'Seerr', '', 60, 15)")
    conn.commit()


def _types_and_seerr_tasks(conn) -> tuple[list[str], int]:
    return ([r["type"] for r in conn.execute("SELECT type FROM instances ORDER BY id")],
            conn.execute("SELECT count(*) FROM scheduled_tasks WHERE task_key = 'seerr_requests_sync'").fetchone()[0])


def test_removing_seerr_takes_its_scheduled_task_too(conn):
    _with_seerr(conn)
    database._migrate_instances_narrow_type_check(conn)
    assert _types_and_seerr_tasks(conn) == (["radarr"], 0)


def test_a_rebuild_that_fails_halfway_leaves_everything_as_it_was(conn, monkeypatch):
    _with_seerr(conn)

    def broken(*_a, **_k):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(database, "_rebuild_instances_table", broken)
    with pytest.raises(sqlite3.OperationalError):
        database._migrate_instances_narrow_type_check(conn)
    assert conn.in_transaction is False
    assert _types_and_seerr_tasks(conn) == (["radarr", "seerr"], 1)

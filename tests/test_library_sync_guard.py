"""Tests for services/library.py::_lib_sync_guard() — the shared active/done
lifecycle around sync_all(). Before this, only start_library_sync_background()
(the manual "sincronizar biblioteca" button) ever set `active`, so a sync
triggered by the scheduled sync-library task or the setup wizard's blocking
/sync never showed up in the UI's sync banner, never blocked the manual
button, and nothing stopped them running concurrently.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from emuwarez_uploadrr.services import library, scheduler
from emuwarez_uploadrr.services.library import sync as library_sync


@pytest.fixture(autouse=True)
def _reset_lib_sync_progress():
    """_LIB_SYNC_PROGRESS is a module-level singleton — reset it around every
    test so state from one test can never leak into the next."""
    with library._LIB_SYNC_LOCK:
        library._LIB_SYNC_PROGRESS.update(
            active=False, done=False, phase="", imported=0, missing=0,
            total=0, instance="", instance_type="", error=None,
        )
    yield
    with library._LIB_SYNC_LOCK:
        library._LIB_SYNC_PROGRESS.update(
            active=False, done=False, phase="", imported=0, missing=0,
            total=0, instance="", instance_type="", error=None,
        )


def test_guard_marks_active_during_and_done_after_success():
    seen_active_inside = None
    with library._lib_sync_guard():
        seen_active_inside = library.get_lib_sync_progress()["active"]
    after = library.get_lib_sync_progress()
    assert seen_active_inside is True
    assert after["active"] is False
    assert after["done"] is True


def test_guard_resets_active_and_records_error_on_failure():
    with pytest.raises(RuntimeError, match="boom"):
        with library._lib_sync_guard():
            raise RuntimeError("boom")
    after = library.get_lib_sync_progress()
    assert after["active"] is False
    assert after["done"] is True
    assert after["error"] == "boom"


def test_guard_refuses_a_second_overlapping_sync():
    with library._lib_sync_guard():
        with pytest.raises(library.SyncAlreadyRunning):
            with library._lib_sync_guard():
                pass
        # The outer (first) guard is still legitimately active.
        assert library.get_lib_sync_progress()["active"] is True
    # Released once the outer guard's `with` block exits.
    assert library.get_lib_sync_progress()["active"] is False


def test_scheduled_library_sync_skips_when_a_sync_is_already_running(isolated_db):
    from emuwarez_uploadrr.database import connect, db_path, init_db
    conn = connect(db_path())
    init_db(conn)
    with library._lib_sync_guard():
        status, summary = scheduler._run_library_sync(conn)
    assert status == "skipped"
    assert "en marcha" in summary.lower()


@pytest.fixture
def deferred_sync_workers(monkeypatch):
    pending = []

    def thread(*, target, daemon):
        assert daemon is True
        return SimpleNamespace(start=lambda: pending.append(target))

    monkeypatch.setattr(library_sync, "threading", SimpleNamespace(Thread=thread))
    return pending


def test_background_sync_reserves_progress_before_returning(client, auth_headers, deferred_sync_workers, monkeypatch):
    starts = []
    library_sync._set_lib_progress(done=True, imported=27, missing=2, error="previous result")

    def sync(_conn, *, include_episodes):
        starts.append(include_episodes)
        library_sync._set_lib_progress(imported=3)

    monkeypatch.setattr(library_sync, "sync_all", sync)
    assert client.post("/api/library/sync-start", headers=auth_headers, json={"include_episodes": False}).json() == {
        "status": "started",
    }
    progress = client.get("/api/library/sync-progress", headers=auth_headers).json()
    assert (progress["active"], progress["done"], progress["imported"], progress["missing"], progress["error"]) == (
        True, False, 0, 0, None,
    )
    assert client.post("/api/library/sync-start", headers=auth_headers).json() == {"status": "started"}
    assert client.post("/api/sync", headers=auth_headers).status_code == 429
    assert len(deferred_sync_workers) == 1

    deferred_sync_workers.pop()()
    progress = client.get("/api/library/sync-progress", headers=auth_headers).json()
    assert (progress["active"], progress["done"], progress["imported"], progress["error"]) == (False, True, 3, None)
    assert starts == [False]


def test_background_sync_thread_failure_releases_reservation(client, auth_headers, monkeypatch):
    def fail():
        raise RuntimeError("could not start sync thread")

    with monkeypatch.context() as patch:
        patch.setattr(library_sync, "threading", SimpleNamespace(Thread=lambda **_: SimpleNamespace(start=fail)))
        with closing(TestClient(client.app, raise_server_exceptions=False)) as failing_client:
            assert failing_client.post("/api/library/sync-start", headers=auth_headers).status_code == 500

    progress = client.get("/api/library/sync-progress", headers=auth_headers).json()
    assert (progress["active"], progress["done"], progress["error"]) == (False, True, "could not start sync thread")
    with library._lib_sync_guard():
        assert library.get_lib_sync_progress()["active"]


def test_background_sync_db_open_failure_can_be_retried(client, auth_headers, deferred_sync_workers, monkeypatch):
    from emuwarez_uploadrr import database

    original_connect = database.connect
    fail_open = False

    def connect(*args, **kwargs):
        if fail_open:
            raise sqlite3.OperationalError("could not open sync database")
        return original_connect(*args, **kwargs)

    monkeypatch.setattr(database, "connect", connect)
    assert client.post("/api/library/sync-start", headers=auth_headers).json() == {"status": "started"}
    fail_open = True
    try:
        deferred_sync_workers.pop()()
    finally:
        fail_open = False
    progress = client.get("/api/library/sync-progress", headers=auth_headers).json()
    assert (progress["active"], progress["done"], progress["error"]) == (False, True, "could not open sync database")

    monkeypatch.setattr(library_sync, "sync_all", lambda *_args, **_kwargs: None)
    assert client.post("/api/library/sync-start", headers=auth_headers).json() == {"status": "started"}
    deferred_sync_workers.pop()()
    progress = client.get("/api/library/sync-progress", headers=auth_headers).json()
    assert (progress["active"], progress["done"], progress["error"]) == (False, True, None)

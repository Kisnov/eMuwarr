"""Unit tests for emuwarez_uploadrr/services/scheduler.py (Phase 11D).

All actual sync work (library/eMuwarez/network) is mocked — these tests
only exercise the scheduler's own bookkeeping (interval enforcement,
claim/due logic, status recording), never real Radarr/Sonarr/eMuwarez
traffic.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from emuwarez_uploadrr.database import connect, db_path, init_db
from emuwarez_uploadrr.services.scheduler import (
    TASK_EMU_CATALOG_FULL,
    TASK_EMU_CATALOG_NEW,
    TASK_EMU_SYNC,
    TASK_LIBRARY_SYNC,
    claim_due_tasks,
    get_scheduled_task,
    list_scheduled_tasks,
    run_scheduled_task,
    running_task_keys,
    set_task_interval,
    tick_due_tasks,
)


@pytest.fixture
def db_conn(isolated_db):
    conn = connect(db_path())
    init_db(conn)
    yield conn
    conn.close()


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

def test_default_tasks_seeded_with_correct_intervals(db_conn):
    tasks = {t["task_key"]: t for t in list_scheduled_tasks(db_conn)}
    assert tasks[TASK_LIBRARY_SYNC]["interval_minutes"] == 30
    assert tasks[TASK_LIBRARY_SYNC]["min_interval_minutes"] == 15
    assert tasks[TASK_LIBRARY_SYNC]["manual_allowed"] == 1


def test_emu_request_sync_is_daily_with_an_hourly_floor(db_conn):
    """Cada 24 h, que son ≤ 9 llamadas a la API por sincronización; el botón sigue valiendo."""
    tarea = {t["task_key"]: t for t in list_scheduled_tasks(db_conn)}[TASK_EMU_SYNC]
    assert (tarea["interval_minutes"], tarea["min_interval_minutes"], tarea["manual_allowed"]) == (1440, 60, 1)
    assert tarea["name"] == "Sincronizar peticiones"
    with pytest.raises(ValueError, match="mínimo"):
        set_task_interval(db_conn, TASK_EMU_SYNC, 30)


def test_list_scheduled_tasks_idempotent(db_conn):
    from emuwarez_uploadrr.services.scheduler import DEFAULT_TASKS

    first = list_scheduled_tasks(db_conn)
    second = list_scheduled_tasks(db_conn)
    assert len(first) == len(second) == len(DEFAULT_TASKS)


# ---------------------------------------------------------------------------
# set_task_interval — minimum enforcement
# ---------------------------------------------------------------------------

def test_set_interval_below_minimum_rejected(db_conn):
    with pytest.raises(ValueError, match="mínimo"):
        set_task_interval(db_conn, TASK_LIBRARY_SYNC, 5)


def test_set_interval_at_minimum_allowed(db_conn):
    task = set_task_interval(db_conn, TASK_LIBRARY_SYNC, 15)
    assert task["interval_minutes"] == 15


def test_set_interval_above_minimum_allowed(db_conn):
    task = set_task_interval(db_conn, TASK_LIBRARY_SYNC, 120)
    assert task["interval_minutes"] == 120


def test_set_interval_unknown_task_raises(db_conn):
    with pytest.raises(ValueError, match="desconocida"):
        set_task_interval(db_conn, "not-a-real-task", 30)


# ---------------------------------------------------------------------------
# run_scheduled_task
# ---------------------------------------------------------------------------

def test_run_library_sync_updates_bookkeeping(db_conn):
    with patch("emuwarez_uploadrr.services.library.sync_all") as mock_sync:
        mock_sync.return_value = {"imported": 5, "missing": 1, "instances": 1, "errors": []}
        result = run_scheduled_task(db_conn, TASK_LIBRARY_SYNC, manual=True)

    assert result["status"] == "completed"
    assert "5" in result["summary"]
    task = get_scheduled_task(db_conn, TASK_LIBRARY_SYNC)
    assert task["last_status"] == "completed"
    assert task["last_run_at"] is not None
    assert task["next_run_at"] is not None


def test_a_task_is_listed_as_running_only_while_its_run_lasts(db_conn):
    seen = []

    def sync(*_args, **_kwargs):
        seen.append(running_task_keys())
        raise RuntimeError("boom")

    with patch("emuwarez_uploadrr.services.library.sync_all", side_effect=sync):
        run_scheduled_task(db_conn, TASK_LIBRARY_SYNC, manual=True)

    assert seen == [frozenset({TASK_LIBRARY_SYNC})]
    # A failed run is over too: nothing stays marked as running.
    assert running_task_keys() == frozenset()


def test_a_second_call_of_a_running_task_does_not_clear_the_first_ones_mark(db_conn):
    """The second call returns first (its own guard skips it); the first is still running and must stay marked."""
    seen = []

    def sync(*_args, **_kwargs):
        if not seen:
            seen.append("outer")
            run_scheduled_task(db_conn, TASK_LIBRARY_SYNC, manual=True)
            seen.append(running_task_keys())
        return {"imported": 0, "missing": 0, "instances": 0, "errors": []}

    with patch("emuwarez_uploadrr.services.library.sync_all", side_effect=sync):
        run_scheduled_task(db_conn, TASK_LIBRARY_SYNC, manual=True)

    assert seen == ["outer", frozenset({TASK_LIBRARY_SYNC})]
    assert running_task_keys() == frozenset()


def test_the_full_catalog_task_is_running_while_its_walk_lasts(db_conn):
    """Its executor only starts the walk in a thread; the walk's progress says when it is over."""
    with patch("emuwarez_uploadrr.services.emu_catalog.get_sync_progress",
               return_value={"active": True, "mode": "full"}):
        assert running_task_keys() == frozenset({TASK_EMU_CATALOG_FULL})
    with patch("emuwarez_uploadrr.services.emu_catalog.get_sync_progress",
               return_value={"active": True, "mode": "incremental"}):
        assert running_task_keys() == frozenset({TASK_EMU_CATALOG_NEW})
    with patch("emuwarez_uploadrr.services.emu_catalog.get_sync_progress", return_value={"active": False}):
        assert running_task_keys() == frozenset()


def test_run_library_sync_failure_recorded_not_raised(db_conn):
    with patch("emuwarez_uploadrr.services.library.sync_all", side_effect=RuntimeError("boom")):
        result = run_scheduled_task(db_conn, TASK_LIBRARY_SYNC, manual=True)

    assert result["status"] == "failed"
    assert "boom" in result["summary"]
    task = get_scheduled_task(db_conn, TASK_LIBRARY_SYNC)
    assert task["last_status"] == "failed"


def test_run_unknown_task_raises(db_conn):
    with pytest.raises(ValueError, match="desconocida"):
        run_scheduled_task(db_conn, "not-a-real-task", manual=False)


# ---------------------------------------------------------------------------
# claim_due_tasks
# ---------------------------------------------------------------------------

def test_claim_due_tasks_all_due_initially(db_conn):
    from emuwarez_uploadrr.services.scheduler import DEFAULT_TASKS, WAIT_FIRST_INTERVAL

    claimed = claim_due_tasks(db_conn)
    assert set(claimed) == {t[0] for t in DEFAULT_TASKS} - WAIT_FIRST_INTERVAL


def test_claim_due_tasks_does_not_reclaim_immediately(db_conn):
    from emuwarez_uploadrr.services.scheduler import DEFAULT_TASKS, WAIT_FIRST_INTERVAL

    first = claim_due_tasks(db_conn)
    assert len(first) == len(DEFAULT_TASKS) - len(WAIT_FIRST_INTERVAL)
    second = claim_due_tasks(db_conn)
    assert second == []  # grace window pushed next_run_at forward


def test_claim_due_tasks_respects_disabled_flag(db_conn):
    list_scheduled_tasks(db_conn)  # seeds the default rows first
    db_conn.execute("UPDATE scheduled_tasks SET enabled = 0 WHERE task_key = ?", (TASK_LIBRARY_SYNC,))
    db_conn.commit()
    claimed = claim_due_tasks(db_conn)
    assert TASK_LIBRARY_SYNC not in claimed


# ---------------------------------------------------------------------------
# tick_due_tasks — full loop, still all mocked
# ---------------------------------------------------------------------------

def test_tick_due_tasks_runs_all_on_first_tick(isolated_db):
    from emuwarez_uploadrr.services.scheduler import DEFAULT_TASKS, WAIT_FIRST_INTERVAL

    with patch("emuwarez_uploadrr.services.library.sync_all") as mock_lib, \
         patch("emuwarez_uploadrr.services.requests.sync_emu_requests") as mock_emu, \
         patch("emuwarez_uploadrr.services.version_info.estado_de_version") as mock_ver:
        mock_lib.return_value = {"imported": 0, "missing": 0, "instances": 0, "errors": []}
        mock_emu.return_value = {"status": "ok", "imported": 0, "matched": 0}
        # Sin manifiesto publicado: la comprobación de versión no puede
        # comparar y se salta, que es un resultado válido de la tarea.
        mock_ver.return_value = {"estado": "desconocido", "motivo": "sin manifiesto",
                                 "version": "0.2.0", "commit_corto": None, "ultima": {}}
        results = tick_due_tasks()

    task_keys = {r["task_key"] for r in results}
    assert task_keys == {t[0] for t in DEFAULT_TASKS} - WAIT_FIRST_INTERVAL
    assert all(r["status"] in ("completed", "skipped") for r in results)


def test_tick_due_tasks_second_tick_runs_nothing(isolated_db):
    with patch("emuwarez_uploadrr.services.library.sync_all") as mock_lib:
        mock_lib.return_value = {"imported": 0, "missing": 0, "instances": 0, "errors": []}
        tick_due_tasks()
        second_results = tick_due_tasks()

    assert second_results == []


# ---------------------------------------------------------------------------
# Sincronización de peticiones de eMuwarez
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("resultado, estado, texto", [
    ({"status": "ok", "imported": 12, "matched": 3}, "completed", "12 peticiones importadas, 3 cruces"),
    ({"status": "throttled", "wait_seconds": 90}, "skipped", "Esperando 90s"),
])
def test_emu_request_sync_records_what_happened(db_conn, resultado, estado, texto):
    with patch("emuwarez_uploadrr.services.requests.sync_emu_requests", return_value=resultado) as mock_emu:
        run = run_scheduled_task(db_conn, TASK_EMU_SYNC)

    mock_emu.assert_called_once_with(db_conn, force=False)
    assert run["status"] == estado
    assert texto in run["summary"]
    assert get_scheduled_task(db_conn, TASK_EMU_SYNC)["last_status"] == estado


def test_emu_request_sync_waits_for_an_upload_and_runs_next_tick(db_conn):
    db_conn.execute("INSERT INTO upload_jobs (title, path, status) VALUES ('X', '/x', 'running')")
    db_conn.commit()
    run = run_scheduled_task(db_conn, TASK_EMU_SYNC)

    assert (run["status"], "subida en marcha" in run["summary"]) == ("skipped", True)
    tarea = get_scheduled_task(db_conn, TASK_EMU_SYNC)
    assert tarea["last_run_at"] is None  # no cuenta como ejecución
    assert TASK_EMU_SYNC in claim_due_tasks(db_conn)  # y se reintenta en el siguiente tick


def test_emu_request_sync_failure_is_recorded_with_its_message(db_conn):
    from emuwarez_uploadrr.integrations.base import IntegrationError

    error = IntegrationError("eMuwarez ha rechazado la API key (¿ratio por debajo de 1?)", status=401)
    with patch("emuwarez_uploadrr.services.requests.sync_emu_requests", side_effect=error):
        run = run_scheduled_task(db_conn, TASK_EMU_SYNC)

    assert run["status"] == "failed"
    assert run["summary"] == "eMuwarez ha rechazado la API key (¿ratio por debajo de 1?)"


# ---------------------------------------------------------------------------
# Sincronización completa del catálogo de eMuwarez
# ---------------------------------------------------------------------------

def test_full_catalog_sync_is_weekly_with_a_daily_floor(db_conn):
    tarea = {t["task_key"]: t for t in list_scheduled_tasks(db_conn)}[TASK_EMU_CATALOG_FULL]
    assert (tarea["interval_minutes"], tarea["min_interval_minutes"], tarea["manual_allowed"]) == (43200, 1440, 1)


def test_a_full_catalog_task_left_weekly_becomes_monthly_once(db_conn):
    """Installs from before the daily read kept 10080; one the user set to another interval keeps it."""
    from emuwarez_uploadrr.database import set_state
    from emuwarez_uploadrr.services.scheduler import FULL_CATALOG_MONTHLY_STATE_KEY
    list_scheduled_tasks(db_conn)
    ayer = datetime.now(timezone.utc) - timedelta(days=1)
    db_conn.execute("UPDATE scheduled_tasks SET interval_minutes = 10080, last_run_at = ? WHERE task_key = ?",
                    (ayer.isoformat(), TASK_EMU_CATALOG_FULL))
    set_state(db_conn, FULL_CATALOG_MONTHLY_STATE_KEY, "")
    db_conn.commit()
    tarea = {t["task_key"]: t for t in list_scheduled_tasks(db_conn)}[TASK_EMU_CATALOG_FULL]
    assert tarea["interval_minutes"] == 43200
    assert abs(datetime.fromisoformat(tarea["next_run_at"]) - (ayer + timedelta(days=30))) < timedelta(seconds=1)
    # Once only: a weekly interval the user picks afterwards stays.
    # (A task that never ran keeps its next run: see the test below.)
    db_conn.execute("UPDATE scheduled_tasks SET interval_minutes = 10080 WHERE task_key = ?", (TASK_EMU_CATALOG_FULL,))
    db_conn.commit()
    assert {t["task_key"]: t for t in list_scheduled_tasks(db_conn)}[TASK_EMU_CATALOG_FULL]["interval_minutes"] == 10080


def test_the_new_torrents_catalog_task_is_daily_and_reads_only_what_is_new(db_conn):
    tarea = {t["task_key"]: t for t in list_scheduled_tasks(db_conn)}[TASK_EMU_CATALOG_NEW]
    assert (tarea["interval_minutes"], tarea["min_interval_minutes"], tarea["manual_allowed"]) == (1440, 60, 1)
    with patch("emuwarez_uploadrr.services.emu_catalog.start_emu_sync_background",
               return_value={"status": "started"}) as mock_sync:
        run = run_scheduled_task(db_conn, TASK_EMU_CATALOG_NEW)
    mock_sync.assert_called_once_with(mode="incremental")
    assert run["status"] == "completed"
    with patch("emuwarez_uploadrr.services.emu_catalog.start_emu_sync_background",
               return_value={"status": "throttled", "wait_seconds": 60}):
        run = run_scheduled_task(db_conn, TASK_EMU_CATALOG_NEW, manual=True)
    assert (run["status"], "1 hora" in run["summary"]) == ("skipped", True)
    # A throttled read comes back a minute after the throttle lifts, not a day later.
    espera = datetime.fromisoformat(run["next_run_at"]) - datetime.now(timezone.utc)
    assert timedelta(seconds=100) < espera <= timedelta(seconds=121)


def test_the_new_torrents_catalog_task_waits_a_day_for_its_first_run(db_conn):
    """It arrives with an update, usually right after a full read: it must not fire at the next startup."""
    db_conn.execute("DELETE FROM scheduled_tasks WHERE task_key = ?", (TASK_EMU_CATALOG_NEW,))
    db_conn.commit()
    tarea = {t["task_key"]: t for t in list_scheduled_tasks(db_conn)}[TASK_EMU_CATALOG_NEW]
    espera = datetime.fromisoformat(tarea["next_run_at"]) - datetime.now(timezone.utc)
    assert timedelta(hours=23) < espera <= timedelta(days=1)
    assert TASK_EMU_CATALOG_NEW not in claim_due_tasks(db_conn)


def test_a_weekly_full_catalog_task_that_never_ran_keeps_its_next_run(db_conn):
    from emuwarez_uploadrr.database import set_state
    from emuwarez_uploadrr.services.scheduler import FULL_CATALOG_MONTHLY_STATE_KEY
    list_scheduled_tasks(db_conn)
    db_conn.execute("UPDATE scheduled_tasks SET interval_minutes = 10080, last_run_at = NULL, next_run_at = NULL "
                    "WHERE task_key = ?", (TASK_EMU_CATALOG_FULL,))
    set_state(db_conn, FULL_CATALOG_MONTHLY_STATE_KEY, "")
    db_conn.commit()
    tarea = {t["task_key"]: t for t in list_scheduled_tasks(db_conn)}[TASK_EMU_CATALOG_FULL]
    assert (tarea["interval_minutes"], tarea["next_run_at"]) == (43200, None)


def test_full_catalog_sync_is_scheduled_when_due_and_not_before(isolated_db):
    conn = connect(db_path())
    init_db(conn)
    try:
        with patch("emuwarez_uploadrr.services.emu_catalog.start_emu_sync_background",
                   return_value={"status": "started"}) as mock_sync:
            assert TASK_EMU_CATALOG_FULL in claim_due_tasks(conn)  # nunca ha corrido: toca
            run = run_scheduled_task(conn, TASK_EMU_CATALOG_FULL)
            mock_sync.assert_called_once_with(mode="full")
            assert run["status"] == "completed"
            assert TASK_EMU_CATALOG_FULL not in claim_due_tasks(conn)  # recién hecha: no toca

            hace_una_semana = (datetime.now(timezone.utc) - timedelta(minutes=10081)).isoformat()
            conn.execute("UPDATE scheduled_tasks SET next_run_at = ? WHERE task_key = ?",
                         (hace_una_semana, TASK_EMU_CATALOG_FULL))
            conn.commit()
            assert TASK_EMU_CATALOG_FULL in claim_due_tasks(conn)  # pasado el intervalo: vuelve a tocar
    finally:
        conn.close()


def test_full_catalog_sync_skipped_while_uploading_then_runs_next_tick(isolated_db):
    conn = connect(db_path())
    init_db(conn)
    try:
        conn.execute("INSERT INTO upload_jobs (title, path, status) VALUES ('X', '/x', 'running')")
        conn.commit()
        with patch("emuwarez_uploadrr.services.emu_catalog.threading") as hilo_mod:
            hilo = hilo_mod.Thread
            run = run_scheduled_task(conn, TASK_EMU_CATALOG_FULL)
            assert (run["status"], "subida en marcha" in run["summary"]) == ("skipped", True)
            hilo.assert_not_called()  # no descargó nada
            assert get_scheduled_task(conn, TASK_EMU_CATALOG_FULL)["last_run_at"] is None  # ni cuenta como ejecución
            assert TASK_EMU_CATALOG_FULL in claim_due_tasks(conn)  # y se reintenta en el siguiente tick

            conn.execute("UPDATE upload_jobs SET status = 'completed'")
            conn.commit()
            run = run_scheduled_task(conn, TASK_EMU_CATALOG_FULL)
            assert run["status"] == "completed"
            hilo.assert_called_once()
    finally:
        from emuwarez_uploadrr.services import emu_catalog
        emu_catalog._set_progress(active=False)
        conn.close()


def test_full_catalog_sync_waits_for_a_catalog_sync_already_running(db_conn):
    from emuwarez_uploadrr.services import emu_catalog
    emu_catalog._set_progress(active=True)
    try:
        with patch("emuwarez_uploadrr.services.emu_catalog.threading") as hilo_mod:
            run = run_scheduled_task(db_conn, TASK_EMU_CATALOG_FULL)
            hilo_mod.Thread.assert_not_called()
        assert run["status"] == "skipped"
        assert get_scheduled_task(db_conn, TASK_EMU_CATALOG_FULL)["last_run_at"] is None
        assert TASK_EMU_CATALOG_FULL in claim_due_tasks(db_conn)
    finally:
        emu_catalog._set_progress(active=False)


def test_el_nombre_de_una_tarea_ya_instalada_se_pone_al_dia_sin_tocar_cada_cuanto_corre(db_conn):
    from emuwarez_uploadrr.services.scheduler import ensure_default_tasks
    set_task_interval(db_conn, TASK_EMU_SYNC, 720)
    db_conn.execute("UPDATE scheduled_tasks SET name = 'Sincronizar peticiones eMuwarez', description = 'vieja' "
                    "WHERE task_key = ?", (TASK_EMU_SYNC,))
    db_conn.commit()
    ensure_default_tasks(db_conn)
    tarea = {t["task_key"]: t for t in list_scheduled_tasks(db_conn)}[TASK_EMU_SYNC]
    assert tarea["name"] == "Sincronizar peticiones" and "cada otro tracker con clave" in tarea["description"]
    assert tarea["interval_minutes"] == 720

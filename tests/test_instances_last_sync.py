"""Instancias shows how each instance's last library sync ended and how many titles it brings, from the API list."""
from __future__ import annotations

from emuwarez_uploadrr.integrations.base import IntegrationError
from emuwarez_uploadrr.services import library
from emuwarez_uploadrr.services.instances import last_syncs, record_instance_sync, top_level_item_counts

from tests import arr_falso
from tests.arr_falso import RADARR, SONARR, _con_serie, _peli, _serie

arr, conn, _progreso_aparte = arr_falso.arr, arr_falso.conn, arr_falso._progreso_aparte


def test_the_scheduled_sync_records_each_instance_outcome(conn, arr):
    arr["peliculas"] = [_peli(1, "Matrix"), _peli(2, "Heat")]
    arr["series"] = IntegrationError("No se pudo conectar")

    library.sync_all(conn)

    syncs = last_syncs(conn)
    assert syncs[RADARR]["error"] is None and syncs[RADARR]["imported"] == 2 and syncs[RADARR]["at"]
    assert syncs[SONARR]["error"] and syncs[SONARR]["imported"] == 0
    assert top_level_item_counts(conn)[RADARR] == 2


def test_a_later_sync_that_works_replaces_the_failure(conn, arr):
    arr["peliculas"] = [_peli(1, "Matrix")]
    arr["series"] = IntegrationError("No se pudo conectar")
    library.sync_all(conn)
    assert last_syncs(conn)[SONARR]["error"]

    arr["series"] = []
    _con_serie(arr, 20, [1, 2])
    library.sync_all(conn, include_episodes=True)

    assert last_syncs(conn)[SONARR]["error"] is None
    # A series counts once: its seasons and episodes are not titles of their own.
    assert top_level_item_counts(conn)[SONARR] == 1


def test_one_instance_sync_records_its_outcome_too(conn, arr):
    arr["peliculas"] = IntegrationError("No se pudo conectar")
    try:
        library.sync_instance_con_candado(conn, RADARR)
    except IntegrationError:
        pass
    assert last_syncs(conn)[RADARR]["error"]

    arr["peliculas"] = [_peli(1, "Matrix")]
    assert library.sync_instance_con_candado(conn, RADARR) == (1, 0)
    assert last_syncs(conn)[RADARR] == {**last_syncs(conn)[RADARR], "imported": 1, "missing": 0, "error": None}


def test_a_radarr_failure_is_replaced_by_a_success_without_episodes(conn, arr):
    # The episodes flag only changes Sonarr's walk: Radarr reads the same catalogue either way.
    arr["peliculas"] = IntegrationError("No se pudo conectar")
    try:
        library.sync_instance_con_candado(conn, RADARR)
    except IntegrationError:
        pass
    assert last_syncs(conn)[RADARR]["error"]

    arr["peliculas"] = [_peli(1, "Matrix")]
    library.sync_all(conn)

    assert last_syncs(conn)[RADARR]["error"] is None


def test_a_series_that_fails_halfway_keeps_the_unavailable_count_it_reached(conn, arr):
    # The series row is written (and counted as unavailable) before its episodes are read, and those fail.
    arr["series"] = [_serie(30)]
    arr["archivos"][30] = IntegrationError("Sonarr cortó la respuesta")

    library.sync_all(conn, include_episodes=True)

    note = last_syncs(conn)[SONARR]
    assert note["partial"] and note["error"]
    assert note["missing"] == 1


def test_a_broken_stored_note_is_skipped(conn):
    from emuwarez_uploadrr.database import set_state
    set_state(conn, f"library_sync:{SONARR}", "[not json")
    set_state(conn, "library_sync:abc", "{}")
    assert last_syncs(conn) == {}
    record_instance_sync(conn, RADARR, imported=3, missing=1)
    assert last_syncs(conn)[RADARR]["imported"] == 3
    assert SONARR not in last_syncs(conn)


def test_a_partial_sync_keeps_its_counts_and_its_error(conn, arr):
    for s in (20, 30):
        _con_serie(arr, s, [1, 2])
    arr["capitulos"][30] = IntegrationError("HTTP 500")
    arr["peliculas"] = [_peli(1, "Matrix")]

    result = library.sync_all(conn, include_episodes=True)

    note = last_syncs(conn)[SONARR]
    assert note["imported"] > 0 and note["error"]
    assert result["partial"] == 1 and result["failed"] == 0
    assert last_syncs(conn)[RADARR]["error"] is None


def _sonarr_fails(monkeypatch, exc_for):
    from emuwarez_uploadrr.services.library import sync as sync_mod
    real = sync_mod.sync_instance

    def fake(c, instance, **kwargs):
        if instance.id == SONARR:
            kwargs["on_progress"](3)
            kwargs["reached"]["missing"] = 1  # one of the three was unavailable
            raise exc_for(sync_mod)
        return real(c, instance, **kwargs)
    monkeypatch.setattr(sync_mod, "sync_instance", fake)


def test_a_partial_sync_that_imported_nothing_is_still_partial(conn, arr, monkeypatch):
    # The outcome travels as `partial`, so Instancias and the task summary agree whatever the count.
    _sonarr_fails(monkeypatch, lambda m: m.SincronizacionParcial("1 serie(s) sin sincronizar", imported=0, missing=0))
    arr["peliculas"] = [_peli(1, "Matrix")]

    result = library.sync_all(conn, include_episodes=True)

    note = last_syncs(conn)[SONARR]
    assert note["imported"] == 0 and note["error"] and note["partial"] is True
    assert result["partial"] == 1 and result["failed"] == 0


def test_a_failure_keeps_the_progress_it_reached(conn, arr, monkeypatch):
    _sonarr_fails(monkeypatch, lambda m: IntegrationError("se cortó"))
    arr["peliculas"] = [_peli(1, "Matrix")]

    result = library.sync_all(conn, include_episodes=True)

    note = last_syncs(conn)[SONARR]
    assert note["imported"] == 3 and note["missing"] == 1 and note["error"] and note["partial"] is False
    assert result["failed"] == 1 and result["partial"] == 0


def test_a_one_instance_failure_keeps_the_progress_it_reached(conn, arr, monkeypatch):
    _sonarr_fails(monkeypatch, lambda m: IntegrationError("se cortó"))
    try:
        library.sync_instance_con_candado(conn, SONARR)
    except IntegrationError:
        pass
    assert last_syncs(conn)[SONARR]["imported"] == 3 and last_syncs(conn)[SONARR]["missing"] == 1


def test_a_success_without_episodes_keeps_an_episode_failure(conn):
    record_instance_sync(conn, SONARR, imported=1, missing=0, error="HTTP 500")
    record_instance_sync(conn, SONARR, imported=2, missing=0, episodes=False)
    assert last_syncs(conn)[SONARR]["error"] == "HTTP 500"
    # Nor does a failure without episodes: otherwise a later success without them would erase the wider failure.
    record_instance_sync(conn, SONARR, imported=0, missing=0, error="Sonarr no responde", episodes=False)
    record_instance_sync(conn, SONARR, imported=2, missing=0, episodes=False)
    assert last_syncs(conn)[SONARR]["error"] == "HTTP 500"
    # A run with episodes settles it.
    record_instance_sync(conn, SONARR, imported=2, missing=0)
    assert last_syncs(conn)[SONARR]["error"] is None


def test_a_note_for_a_removed_instance_is_not_written(conn):
    from emuwarez_uploadrr.services.instances import remove_instance
    assert remove_instance(conn, RADARR)
    record_instance_sync(conn, RADARR, imported=1, missing=0, error="x")
    assert RADARR not in last_syncs(conn)


def test_a_delete_between_the_sync_and_its_note_leaves_no_orphan(conn):
    # Another process deletes the instance while this connection's sync is still running: the write itself checks.
    from emuwarez_uploadrr.database import connect, db_path
    other = connect(db_path())
    try:
        other.execute("DELETE FROM instances WHERE id = ?", (RADARR,))
        other.commit()
    finally:
        other.close()
    record_instance_sync(conn, RADARR, imported=1, missing=0, error="x")
    assert conn.execute("SELECT COUNT(*) FROM app_state WHERE key = ?", (f"library_sync:{RADARR}",)).fetchone()[0] == 0


def test_a_sync_that_read_the_old_server_writes_nothing_after_an_edit(conn):
    from emuwarez_uploadrr.services.instances import get_instance, update_instance
    before = get_instance(conn, RADARR)
    update_instance(conn, RADARR, url="http://otro:7878")
    record_instance_sync(conn, RADARR, imported=5, missing=0, destination=(before.url, before.api_key))
    assert RADARR not in last_syncs(conn)
    now = get_instance(conn, RADARR)
    record_instance_sync(conn, RADARR, imported=1, missing=0, destination=(now.url, now.api_key))
    assert last_syncs(conn)[RADARR]["imported"] == 1


def test_the_scope_check_reads_the_note_in_the_same_write(conn):
    # Another process stores an episode failure; this connection's success without episodes, written after it, keeps it.
    from emuwarez_uploadrr.database import connect, db_path
    other = connect(db_path())
    try:
        record_instance_sync(other, SONARR, imported=1, missing=0, error="HTTP 500")
    finally:
        other.close()
    record_instance_sync(conn, SONARR, imported=2, missing=0, episodes=False)
    assert last_syncs(conn)[SONARR]["error"] == "HTTP 500"


def test_pointing_the_instance_elsewhere_drops_its_note(conn):
    from emuwarez_uploadrr.services.instances import get_instance, update_instance
    record_instance_sync(conn, RADARR, imported=1, missing=0)
    url = get_instance(conn, RADARR).url
    update_instance(conn, RADARR, url=url, name="Otro nombre")
    assert RADARR in last_syncs(conn)
    update_instance(conn, RADARR, url="http://otro:7878")
    assert RADARR not in last_syncs(conn)


def test_a_key_with_a_non_ascii_digit_is_skipped(conn):
    from emuwarez_uploadrr.database import set_state
    set_state(conn, "library_sync:\u00b2", "{}")
    assert last_syncs(conn) == {}


def test_a_note_that_cannot_be_saved_never_breaks_the_sync(conn, arr, monkeypatch):
    from emuwarez_uploadrr.services import instances

    def broken(*_args, **_kwargs):
        raise RuntimeError("disk on fire")
    monkeypatch.setattr(instances, "_write_note", broken)
    arr["peliculas"] = [_peli(1, "Matrix")]

    # Neither the one-instance sync nor the scheduled one turns into a failure.
    assert library.sync_instance_con_candado(conn, RADARR) == (1, 0)
    assert library.sync_all(conn)["status"] == "completed"
    assert last_syncs(conn) == {}


def test_removing_an_instance_drops_its_note(conn):
    from emuwarez_uploadrr.services.instances import remove_instance
    record_instance_sync(conn, RADARR, imported=1, missing=0)
    assert remove_instance(conn, RADARR)
    assert RADARR not in last_syncs(conn)


def test_the_task_summary_counts_failed_and_partial_instances_apart(monkeypatch):
    from emuwarez_uploadrr.services import library as lib, scheduler
    monkeypatch.setattr(lib, "sync_all", lambda *_a, **_k: {
        "imported": 5, "missing": 0, "errors": ["a", "b", "c"], "failed": 2, "partial": 1, "status": "completed"})
    _status, summary = scheduler._run_library_sync(None)
    assert summary == "5 elementos importados, 0 no disponibles (2 instancias con error) (1 instancia leída en parte)"


def test_the_instances_list_carries_count_and_last_sync(client, auth_headers):
    from emuwarez_uploadrr.database import connect, db_path, init_db
    c = connect(db_path()); init_db(c)
    try:
        c.execute("INSERT INTO instances (id, type, name, url, api_key) VALUES (7, 'radarr', 'R', 'http://r', 'clave')")
        c.execute("INSERT INTO library_items (item_type, title, instance_id, instance_type, instance_name, external_id,"
                  " local_status) VALUES ('movie', 'Matrix', 7, 'radarr', 'R', '1', 'available')")
        c.commit()
        record_instance_sync(c, 7, imported=1, missing=0, error="No responde")
    finally:
        c.close()

    body = client.get("/api/instances", headers=auth_headers).json()
    row = next(r for r in body if r["id"] == 7)
    assert row["item_count"] == 1
    assert row["last_sync"]["error"] == "No responde" and row["last_sync"]["imported"] == 1


def test_an_edit_takes_the_write_lock_before_reading_the_old_server(conn, monkeypatch):
    # Another edit can't land between the «before» read and the UPDATE: the read already runs inside the write.
    from emuwarez_uploadrr.services import instances
    seen = []
    original = instances.forget_instance_sync
    monkeypatch.setattr(instances, "forget_instance_sync", lambda c, i: (seen.append(c.in_transaction), original(c, i)))
    record_instance_sync(conn, RADARR, imported=1, missing=0)
    assert not conn.in_transaction
    instances.update_instance(conn, RADARR, url="http://192.168.1.60:7878")
    assert seen == [True] and RADARR not in last_syncs(conn)


def test_the_list_reads_rows_and_notes_together(conn):
    from emuwarez_uploadrr.services.instances import instance_list_snapshot
    record_instance_sync(conn, RADARR, imported=4, missing=1)
    rows, counts, syncs = instance_list_snapshot(conn)
    assert {r["id"] for r in rows} >= {RADARR, SONARR}
    assert syncs[RADARR]["imported"] == 4 and isinstance(counts, dict)
    assert not conn.in_transaction


def test_one_instance_sync_leaves_its_unavailable_count_in_the_bar(conn, arr):
    # The closing message after «Sincronizar» on one instance reads the shared progress.
    arr["peliculas"] = [_peli(1, "Matrix"), _peli(2, "Heat", con_archivo=False)]

    assert library.sync_instance_con_candado(conn, RADARR) == (2, 1)

    progress = library.get_lib_sync_progress()
    assert progress["imported"] == 2 and progress["missing"] == 1

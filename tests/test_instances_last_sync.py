"""Instancias shows how each instance's last library sync ended and how many titles it brings, from the API list."""
from __future__ import annotations

from emuwarez_uploadrr.integrations.base import IntegrationError
from emuwarez_uploadrr.services import library
from emuwarez_uploadrr.services.instances import last_syncs, record_instance_sync, top_level_item_counts

from tests import arr_falso
from tests.arr_falso import RADARR, SONARR, _con_serie, _peli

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


def test_a_broken_stored_note_reads_as_none(conn):
    from emuwarez_uploadrr.database import set_state
    set_state(conn, "library_sync_by_instance", "[not a dict")
    assert last_syncs(conn) == {}
    record_instance_sync(conn, RADARR, imported=3, missing=1)
    assert last_syncs(conn)[RADARR]["imported"] == 3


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

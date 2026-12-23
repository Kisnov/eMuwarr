"""Work that can outlast a reverse proxy's minute answers at once and goes on after the request (background_runs.py):
«Ejecutar ahora» of a task, the sync of one instance and the maintenance operations.

Nothing here talks to Radarr, Sonarr or a tracker: the slow part is an event the test holds.
"""
from __future__ import annotations

import logging
import threading

import pytest

from emuwarez_uploadrr.services import library, maintenance_runs, maintenance_service, scheduler
from emuwarez_uploadrr.services.background_runs import AlreadyRunning, BackgroundRuns
from emuwarez_uploadrr.services.backup_service import RESTORE_CONFIRMATION
from tests.segundo_plano import esperar_run, lanzar

TAREA = "/api/tasks/scheduled/sync-library/run"
INTEGRIDAD = "/api/maintenance/db/integrity-check"


@pytest.fixture
def freno():
    """`freno.wait` holds the work until the test lets it go (or ends)."""
    evento = threading.Event()
    yield evento
    evento.set()


def _tarea(client, headers, clave="sync-library"):
    return next(x for x in client.get("/api/tasks/scheduled", headers=headers).json() if x["task_key"] == clave)


def _operaciones(client, headers):
    return client.get("/api/maintenance/operations", headers=headers).json()


def _restaurar(client, headers, nombre):
    return client.post("/api/maintenance/restore", headers=headers, json={
        "backup_name": nombre, "dry_run": False, "apply": True, "confirmation": RESTORE_CONFIRMATION})


def _espiar(monkeypatch, modulo, mirar):
    """Every event `modulo` publishes, each with what `mirar()` said at that moment."""
    avisos = []
    monkeypatch.setattr(modulo, "publish", lambda tipo, datos=None: avisos.append((tipo, datos, mirar())))
    return avisos


@pytest.fixture
def radarr(client, auth_headers):
    client.post("/api/instances", headers=auth_headers,
                json={"type": "radarr", "name": "R1", "url": "http://r1:7878", "api_key": "k1"})
    return client.get("/api/instances", headers=auth_headers).json()[0]["id"]


# --- «Ejecutar ahora» ------------------------------------------------------------------------------------------------

def test_ejecutar_ahora_contesta_antes_de_que_la_tarea_acabe(client, auth_headers, monkeypatch, freno):
    monkeypatch.setitem(scheduler._EXECUTORS, "sync-library", lambda conn: (freno.wait(20), ("completed", "hecho"))[1])

    resp = client.post(TAREA, headers=auth_headers)

    assert resp.status_code == 200 and resp.json()["status"] == "started"
    run = resp.json()["run"]
    tarea = _tarea(client, auth_headers)
    assert tarea["running"] is True and tarea["manual_run"] == run and run["running"] is True
    otra = client.post(TAREA, headers=auth_headers)
    assert (otra.status_code, otra.json()["detail"]) == (409, "Esta tarea ya se está ejecutando.")

    freno.set()
    acabada = esperar_run(client, auth_headers, TAREA, run["id"])
    assert (acabada["result"]["status"], acabada["result"]["summary"], acabada["error"]) == ("completed", "hecho", None)
    assert _tarea(client, auth_headers)["running"] is False


def test_no_se_restaura_mientras_corre_una_tarea_lanzada_a_mano(client, auth_headers, monkeypatch, freno):
    nombre = lanzar(client, auth_headers, "/api/maintenance/backup", json={})["result"]["archive_name"]
    monkeypatch.setitem(scheduler._EXECUTORS, "sync-library", lambda conn: (freno.wait(20), ("completed", "hecho"))[1])
    run = client.post(TAREA, headers=auth_headers).json()["run"]

    assert _restaurar(client, auth_headers, nombre).status_code == 409

    freno.set()
    esperar_run(client, auth_headers, TAREA, run["id"])
    assert _restaurar(client, auth_headers, nombre).json()["ok"] is True


@pytest.mark.parametrize("estado, evento, mostrado", [
    ("completed", "tarea-terminada", "completed"),
    ("failed", "tarea-terminada", "failed"),
    ("busy", "tarea-aplazada", "skipped"),
])
def test_quien_lee_la_tarea_al_llegar_su_aviso_la_ve_terminada(client, auth_headers, monkeypatch, estado, evento,
                                                               mostrado):
    monkeypatch.setitem(scheduler._EXECUTORS, "sync-library", lambda conn: (estado, "lo que pasó"))
    avisos = _espiar(monkeypatch, scheduler, lambda: scheduler.last_manual_run("sync-library"))

    lanzar(client, auth_headers, TAREA)

    finales = [run for tipo, _, run in avisos if tipo != "tarea-empezada"]
    assert [tipo for tipo, _, _ in avisos] == ["tarea-empezada", evento]
    assert finales[0]["running"] is False
    assert (finales[0]["result"]["status"], finales[0]["result"]["summary"]) == (mostrado, "lo que pasó")


def test_una_tarea_que_no_puede_guardar_su_resultado_no_se_queda_en_marcha(client, auth_headers, monkeypatch):
    monkeypatch.setitem(scheduler._EXECUTORS, "sync-library", lambda conn: ("completed", "hecho"))
    client.get("/api/tasks/scheduled", headers=auth_headers)

    def _sin_disco(*_a):
        raise OSError("disco lleno")

    monkeypatch.setattr(scheduler, "_proxima_ejecucion", _sin_disco)
    avisos = _espiar(monkeypatch, scheduler, lambda: scheduler.last_manual_run("sync-library")["running"])

    run = lanzar(client, auth_headers, TAREA)

    assert run["result"] is None and "disco lleno" in run["error"]
    assert ("tarea-aplazada", {"task_key": "sync-library"}, False) in avisos
    assert "sync-library" not in scheduler.running_task_keys()


# --- La sincronización de una instancia ------------------------------------------------------------------------------

def test_sincronizar_una_instancia_contesta_antes_de_acabar(client, auth_headers, monkeypatch, radarr, freno):
    monkeypatch.setattr(library.sync, "sync_instance", lambda *a, **k: (freno.wait(20), (7, 2))[1])
    url = f"/api/instances/{radarr}/sync"

    resp = client.post(url, headers=auth_headers)

    assert resp.status_code == 200 and resp.json()["run"]["running"] is True
    assert client.get("/api/instances", headers=auth_headers).json()[0]["sync_run"] == resp.json()["run"]
    assert client.get("/api/library/sync-progress", headers=auth_headers).json()["active"] is True
    assert client.post(url, headers=auth_headers).status_code == 429

    freno.set()
    run = esperar_run(client, auth_headers, url, resp.json()["run"]["id"])
    assert run["result"] == {"imported": 7, "missing": 2, "errors": [],
                             "message": "Instancia 'R1' sincronizada: 7 elementos, 2 no disponibles"}


def test_quien_lee_la_instancia_al_llegar_su_aviso_ve_como_acabo(client, auth_headers, monkeypatch, radarr):
    def _falla(*_a, **_k):
        raise RuntimeError("Radarr se cayó")

    monkeypatch.setattr(library.sync, "sync_instance", _falla)
    avisos = _espiar(monkeypatch, library.sync, lambda: library.last_instance_run(radarr))

    lanzar(client, auth_headers, f"/api/instances/{radarr}/sync")

    assert [tipo for tipo, _, _ in avisos] == ["sync-empezada", "sync-terminada"]
    assert avisos[-1][2]["running"] is False and avisos[-1][2]["error"] == "Error en sync: Radarr se cayó"
    assert library.get_lib_sync_progress()["error"] == "Radarr se cayó"


def test_si_el_hilo_no_arranca_la_sincronizacion_no_se_queda_reservada(client, auth_headers, monkeypatch, radarr):
    from emuwarez_uploadrr.database import db
    from emuwarez_uploadrr.services.instances import get_instance
    with db() as conn:
        instancia = get_instance(conn, radarr)

    def _sin_hilos(self):
        raise RuntimeError("can't start new thread")

    with monkeypatch.context() as m:
        m.setattr(threading.Thread, "start", _sin_hilos)
        with pytest.raises(RuntimeError):
            library.start_instance_sync_background(instancia)

    assert library.get_lib_sync_progress()["active"] is False
    assert library.last_instance_run(radarr) is None or not library.last_instance_run(radarr)["running"]


# --- Mantenimiento ---------------------------------------------------------------------------------------------------

def test_una_operacion_de_mantenimiento_a_la_vez_y_la_restauracion_la_espera(client, auth_headers, monkeypatch, freno):
    nombre = lanzar(client, auth_headers, "/api/maintenance/backup", json={})["result"]["archive_name"]
    monkeypatch.setattr(maintenance_service, "run_database_integrity_check",
                        lambda: (freno.wait(20), {"ok": True, "message": "Integridad OK"})[1])

    resp = client.post(INTEGRIDAD, headers=auth_headers)

    assert resp.status_code == 200
    assert _operaciones(client, auth_headers)["integrity_check"] == resp.json()["run"]
    for url, cuerpo in ((INTEGRIDAD, None), ("/api/maintenance/backup", {}), ("/api/maintenance/db/vacuum", {
            "dry_run": False, "apply": True, "confirmation": maintenance_service.VACUUM_CONFIRMATION})):
        otra = client.post(url, headers=auth_headers, json=cuerpo)
        assert (otra.status_code, otra.json()["detail"]) == (
            409, "Ya hay una operación de mantenimiento en marcha. Espera a que termine.")
    # The preview only reads a few numbers: it still answers.
    assert client.post("/api/maintenance/db/vacuum", headers=auth_headers, json={}).json()["action"] == "preview"
    assert _restaurar(client, auth_headers, nombre).status_code == 409

    freno.set()
    run = esperar_run(client, auth_headers, INTEGRIDAD, resp.json()["run"]["id"])
    assert run["result"]["message"] == "Integridad OK"
    assert _restaurar(client, auth_headers, nombre).json()["ok"] is True


def test_vacuum_de_verdad_por_la_api(client, auth_headers, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    avisos = _espiar(monkeypatch, maintenance_runs, lambda: maintenance_runs.last_runs()["vacuum"]["running"])

    run = lanzar(client, auth_headers, "/api/maintenance/db/vacuum", json={
        "dry_run": False, "apply": True, "confirmation": maintenance_service.VACUUM_CONFIRMATION})

    assert run["result"]["ok"] is True and run["result"]["action"] == "vacuum"
    assert avisos == [("mantenimiento-terminado", {"operation": "vacuum"}, False)]
    lineas = [r.getMessage() for r in caplog.records if r.getMessage().startswith("[maintenance]")]
    assert [linea.split(" ")[1] for linea in lineas] == ["[start]", "[end]"]


def test_un_backup_que_revienta_se_cuenta_y_deja_hacer_otro(client, auth_headers, monkeypatch, caplog):
    from emuwarez_uploadrr.services import backup_service
    real = backup_service.create_config_backup

    def _sin_disco(**_k):
        raise OSError("disco lleno")

    monkeypatch.setattr(backup_service, "create_config_backup", _sin_disco)
    run = lanzar(client, auth_headers, "/api/maintenance/backup", json={})
    assert run["result"] is None and "disco lleno" in run["error"]
    assert any("[maintenance] [fail] operation=backup" in r.getMessage() for r in caplog.records)

    monkeypatch.setattr(backup_service, "create_config_backup", real)
    assert lanzar(client, auth_headers, "/api/maintenance/backup", json={})["result"]["ok"] is True


def test_un_fallo_inesperado_deja_su_traza_en_el_log_y_no_en_la_respuesta(client, auth_headers, monkeypatch, caplog):
    def _bug():
        raise KeyError("columna_interna")

    monkeypatch.setattr(maintenance_service, "run_database_integrity_check", _bug)
    run = lanzar(client, auth_headers, INTEGRIDAD)

    assert run["error"] == "Operación de mantenimiento: error inesperado (el detalle está en los logs)"
    assert any(r.exc_info and r.exc_info[0] is KeyError for r in caplog.records)


def test_la_restauracion_espera_a_una_operacion_que_aun_no_ha_empezado_a_escribir(client, auth_headers, monkeypatch,
                                                                                 freno):
    from contextlib import contextmanager

    from emuwarez_uploadrr.services import backup_service
    nombre = lanzar(client, auth_headers, "/api/maintenance/backup", json={})["result"]["archive_name"]
    real = backup_service.background_db_writer

    @contextmanager
    def _tarda_en_entrar():
        freno.wait(20)
        with real():
            yield

    monkeypatch.setattr(backup_service, "background_db_writer", _tarda_en_entrar)
    run = client.post(INTEGRIDAD, headers=auth_headers).json()["run"]

    assert _restaurar(client, auth_headers, nombre).status_code == 409

    freno.set()
    esperar_run(client, auth_headers, INTEGRIDAD, run["id"])
    assert _restaurar(client, auth_headers, nombre).json()["ok"] is True


def test_las_operaciones_piden_sesion(client):
    assert client.get("/api/maintenance/operations").status_code == 401


# --- El registro de ejecuciones --------------------------------------------------------------------------------------

def test_un_trabajo_que_no_dice_como_acabo_no_se_queda_en_marcha():
    runs = BackgroundRuns("prueba")
    listo = threading.Event()
    runs.start("a", lambda finish: listo.set())
    assert listo.wait(5)
    for hilo in threading.enumerate():
        if hilo.name == "prueba-a":
            hilo.join(5)
    assert runs.last("a")["running"] is False
    assert runs.last("a")["error"] == "Terminó sin decir cómo: mira el registro."


def test_un_trabajo_que_revienta_deja_su_traza_en_el_log_y_no_en_la_respuesta(caplog):
    runs = BackgroundRuns("prueba")

    def _bug(_finish):
        raise KeyError("columna_interna")

    runs.start("a", _bug)
    for hilo in threading.enumerate():
        if hilo.name == "prueba-a":
            hilo.join(5)
    assert runs.last("a")["error"] == "Trabajo en segundo plano: error inesperado (el detalle está en los logs)"
    assert any(r.exc_info and r.exc_info[0] is KeyError for r in caplog.records)


def test_cada_clave_corre_una_vez_y_dos_distintas_a_la_vez(freno):
    runs = BackgroundRuns("prueba")
    runs.start("a", lambda finish: (freno.wait(20), finish(result={}))[1])
    with pytest.raises(AlreadyRunning):
        runs.start("a", lambda finish: None)
    runs.start("b", lambda finish: finish(result={}))
    assert "a" in runs.running()

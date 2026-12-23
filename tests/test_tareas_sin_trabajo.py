"""A scheduled task with nothing to do isn't run: an app with no intake folder, no instance or no tracker key doesn't wake
those tasks up (no «started» event, no task_runs row, no tracker call), and Tareas shows why as «Omitido». The moment
there is work (a folder marked as intake, an instance, a key) the task runs on its next turn."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.database import connect, db_path, init_db, set_state
from emuwarez_uploadrr.services import intake_folder, scheduler
from emuwarez_uploadrr.services import events as events_mod
from emuwarez_uploadrr.services import instance_watch as vig
from emuwarez_uploadrr.services import request_digest
from emuwarez_uploadrr.services.instances import add_instance, get_instance
from emuwarez_uploadrr.services.library import carpeta
from emuwarez_uploadrr.services.settings import set_setting

# The real checks, before the autouse fixture of conftest empties them.
_REALES = dict(scheduler._SIN_TRABAJO)


@pytest.fixture(autouse=True)
def _con_comprobaciones(monkeypatch):
    monkeypatch.setattr(scheduler, "_SIN_TRABAJO", _REALES)
    monkeypatch.setattr(vig, "_was_responding", {})
    monkeypatch.setattr(vig, "_pending_recovery", set())
    monkeypatch.setattr(vig, "_last_look", {})
    intake_folder._OBSERVED.clear()


@pytest.fixture
def conn(isolated_db):
    c = connect(db_path())
    init_db(c)
    yield c
    c.close()


@pytest.fixture
def ejecutores(monkeypatch):
    """Every executor replaced by one that records it was called, and the events the scheduler published."""
    llamadas: list[str] = []
    eventos: list[tuple[str, dict]] = []

    def falso(key):
        def _run(conn):
            llamadas.append(key)
            return "completed", "hecho"
        return _run

    monkeypatch.setattr(scheduler, "_EXECUTORS", {k: falso(k) for k in scheduler._EXECUTORS})
    monkeypatch.setattr(scheduler, "publish", lambda tipo, datos=None: eventos.append((tipo, datos)))
    return llamadas, eventos


TAREAS_SIN_TRABAJO = [
    (scheduler.TASK_LIBRARY_SYNC, "No hay instancias activas que sincronizar"),
    (scheduler.TASK_EMU_SYNC, "Ningún tracker con peticiones tiene su API key en Configuración"),
    (scheduler.TASK_EMU_CATALOG_FULL, "Sin ninguna API key de tracker en Configuración"),
    (scheduler.TASK_EMU_CATALOG_NEW, "Sin ninguna API key de tracker en Configuración"),
    (scheduler.TASK_EMU_CUENTA, "Sin ninguna API key de tracker en Configuración"),
    (scheduler.TASK_EMU_MIS_SUBIDAS, "Sin ninguna API key de tracker en Configuración"),
    (scheduler.TASK_CARPETAS, "No hay nada por identificar en las carpetas manuales"),
    (scheduler.TASK_INTAKE, "No hay carpetas de entrada"),
    (scheduler.TASK_INSTANCE_WATCH, "No hay instancias de Radarr o Sonarr activas"),
    (scheduler.TASK_SEEDING, "qBittorrent no está configurado"),
    (scheduler.TASK_RESUMEN_PETICIONES, "El resumen diario está desactivado (Ajustes → Notificaciones)"),
]


@pytest.mark.parametrize("task_key, motivo", TAREAS_SIN_TRABAJO)
@pytest.mark.parametrize("manual", [False, True])
def test_sin_nada_que_hacer_no_se_ejecuta_y_dice_por_que(conn, ejecutores, task_key, motivo, manual):
    llamadas, eventos = ejecutores
    r = scheduler.run_scheduled_task(conn, task_key, manual=manual)
    assert (r["status"], r["summary"]) == ("skipped", motivo)
    assert llamadas == []
    # Not announced as started nor finished (the Panel reloads on that): Tareas is told it was skipped, so it shows the
    # reason and the next turn.
    assert [e[0] for e in eventos] == [events_mod.EVENT_TASK_SKIPPED]
    tarea = scheduler.get_scheduled_task(conn, task_key)
    assert (tarea["last_status"], tarea["last_summary"]) == ("skipped", motivo)
    assert tarea["last_run_at"] and tarea["next_run_at"]
    assert conn.execute("SELECT COUNT(*) FROM task_runs").fetchone()[0] == 0
    assert task_key not in scheduler.running_task_keys()


def test_cada_tarea_con_comprobacion_esta_en_la_lista_de_este_test():
    assert set(_REALES) == {k for k, _ in TAREAS_SIN_TRABAJO}


def test_el_resto_de_tareas_siempre_corre(conn, ejecutores):
    llamadas, _ = ejecutores
    for key in (scheduler.TASK_BACKUP, scheduler.TASK_MAINTENANCE, scheduler.TASK_CHECK_VERSION):
        assert scheduler.run_scheduled_task(conn, key)["status"] == "completed"
    assert llamadas == [scheduler.TASK_BACKUP, scheduler.TASK_MAINTENANCE, scheduler.TASK_CHECK_VERSION]


def test_una_carpeta_de_entrada_activada_hace_que_la_tarea_corra(conn, ejecutores, tmp_path):
    llamadas, _ = ejecutores
    carpeta_entrada = tmp_path / "entrada"
    carpeta_entrada.mkdir()
    instancia = get_instance(conn, add_instance(conn, "carpeta", "Entrada", str(carpeta_entrada), ""))
    # A manual folder that isn't an intake folder doesn't count.
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_INTAKE)["status"] == "skipped"
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_INTAKE)["status"] == "completed"
    assert llamadas == [scheduler.TASK_INTAKE]
    # And once it is turned off again, it stops.
    intake_folder.save_rules(conn, instancia.id, {"enabled": False, "trackers": ["emu"]})
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_INTAKE)["status"] == "skipped"
    assert llamadas == [scheduler.TASK_INTAKE]


def test_sin_carpetas_de_entrada_olvida_lo_visto(conn):
    intake_folder._OBSERVED[99] = {"a.mkv": (1, 1)}
    assert intake_folder.nothing_to_watch(conn) == "No hay carpetas de entrada"
    assert intake_folder._OBSERVED == {}


@pytest.mark.parametrize("task_key", [scheduler.TASK_EMU_SYNC, scheduler.TASK_EMU_CATALOG_FULL,
                                      scheduler.TASK_EMU_CATALOG_NEW, scheduler.TASK_EMU_CUENTA,
                                      scheduler.TASK_EMU_MIS_SUBIDAS])
@pytest.mark.parametrize("ajuste", ["emu.api_key", "nobs.api_key"])
def test_con_la_clave_de_cualquier_tracker_las_tareas_de_trackers_corren(conn, ejecutores, task_key, ajuste):
    llamadas, _ = ejecutores
    assert scheduler.run_scheduled_task(conn, task_key)["status"] == "skipped"
    set_setting(conn, ajuste, "clave")
    conn.commit()
    assert scheduler.run_scheduled_task(conn, task_key)["status"] == "completed"
    assert llamadas == [task_key]


def test_a_key_of_a_tracker_without_a_requests_api_gives_the_request_sync_nothing_to_read(conn, ejecutores):
    llamadas, _ = ejecutores
    set_setting(conn, "oe.api_key", "clave")  # OnlyEncodes+ has no requests API
    conn.commit()
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_EMU_SYNC)["status"] == "skipped"
    set_setting(conn, "nobs.api_key", "clave")
    conn.commit()
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_EMU_SYNC)["status"] == "completed"
    assert llamadas == [scheduler.TASK_EMU_SYNC]


def test_con_una_instancia_activa_la_sincronizacion_de_bibliotecas_corre(conn, ejecutores):
    llamadas, _ = ejecutores
    radarr_id = add_instance(conn, "radarr", "Radarr", "http://radarr:7878", "clave")
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_LIBRARY_SYNC)["status"] == "completed"
    conn.execute("UPDATE instances SET enabled = 0 WHERE id = ?", (radarr_id,))
    conn.commit()
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_LIBRARY_SYNC)["status"] == "skipped"
    assert llamadas == [scheduler.TASK_LIBRARY_SYNC]


def test_con_la_biblioteca_guardada_la_sincronizacion_corre_aunque_no_haya_instancias(conn, ejecutores):
    """Its recompute pass refreshes what depends on settings (e.g. «ignorar especiales») for items still stored."""
    llamadas, _ = ejecutores
    radarr_id = add_instance(conn, "radarr", "Radarr", "http://radarr:7878", "clave")
    conn.execute("INSERT INTO library_items (instance_id, instance_type, item_type, title, local_status) "
                 "VALUES (?, 'radarr', 'movie', 'X', 'missing')", (radarr_id,))
    conn.execute("UPDATE instances SET enabled = 0 WHERE id = ?", (radarr_id,))
    conn.commit()
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_LIBRARY_SYNC)["status"] == "completed"
    assert llamadas == [scheduler.TASK_LIBRARY_SYNC]


def test_la_clave_del_cli_antiguo_solo_cuenta_para_la_sincronizacion_de_peticiones(conn, ejecutores, monkeypatch):
    """The catalog, the account and the uploads read keys from Configuración only: the old CLI key doesn't wake them."""
    from emuwarez_uploadrr.services import cli_config
    llamadas, _ = ejecutores
    monkeypatch.setattr(cli_config, "emu_api_key", lambda: "clave-del-cli")
    for key in (scheduler.TASK_EMU_CATALOG_NEW, scheduler.TASK_EMU_CUENTA, scheduler.TASK_EMU_MIS_SUBIDAS):
        assert scheduler.run_scheduled_task(conn, key)["status"] == "skipped"
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_EMU_SYNC)["status"] == "completed"
    assert llamadas == [scheduler.TASK_EMU_SYNC]


def test_la_vigilancia_de_instancias_pide_la_opcion_y_una_instancia_arr(conn, ejecutores, tmp_path):
    llamadas, _ = ejecutores
    # A manual folder isn't something to ask «do you answer?»
    add_instance(conn, "carpeta", "Entrada", str(tmp_path), "")
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_INSTANCE_WATCH)["summary"] == \
        "No hay instancias de Radarr o Sonarr activas"
    add_instance(conn, "radarr", "Radarr", "http://radarr:7878", "clave")
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_INSTANCE_WATCH)["status"] == "completed"
    set_setting(conn, "biblioteca.sincronizar_al_volver", "false")
    conn.commit()
    r = scheduler.run_scheduled_task(conn, scheduler.TASK_INSTANCE_WATCH)
    assert (r["status"], r["summary"]) == ("skipped", "Desactivado en Configuración")
    assert llamadas == [scheduler.TASK_INSTANCE_WATCH]


def test_sin_instancias_la_vigilancia_olvida_lo_visto(conn):
    vig._was_responding[5] = False
    vig._last_look[5] = (False, None)
    assert vig.nothing_to_watch(conn) == "No hay instancias de Radarr o Sonarr activas"
    assert vig._was_responding == {} and vig._last_look == {}


def test_la_identificacion_de_carpetas_corre_si_algo_espera_o_queda_un_recalculo(conn, ejecutores, monkeypatch):
    llamadas, _ = ejecutores
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_CARPETAS)["status"] == "skipped"
    monkeypatch.setattr(carpeta, "contar_pendientes", lambda c, instance_id=None: 3)
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_CARPETAS)["status"] == "completed"
    monkeypatch.setattr(carpeta, "contar_pendientes", lambda c, instance_id=None: 0)
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_CARPETAS)["status"] == "skipped"
    # A pass that identified titles and stopped before refreshing what depends on them still owes that refresh.
    set_state(conn, carpeta._RECALCULO_PENDIENTE, "1")
    conn.commit()
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_CARPETAS)["status"] == "completed"
    assert llamadas == [scheduler.TASK_CARPETAS, scheduler.TASK_CARPETAS]


def test_el_resumen_de_peticiones_corre_solo_con_peticiones_apuntadas(conn, ejecutores):
    llamadas, _ = ejecutores
    set_setting(conn, "notify.peticiones.modo", "resumen")
    conn.commit()
    r = scheduler.run_scheduled_task(conn, scheduler.TASK_RESUMEN_PETICIONES)
    assert (r["status"], r["summary"]) == ("skipped", "No hay peticiones nuevas que resumir")
    request_digest.apuntar(conn, [1, 2])
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_RESUMEN_PETICIONES)["status"] == "completed"
    # Off with requests still noted: it runs once so that run drops them (enviar_resumen); then it stops.
    set_setting(conn, "notify.peticiones.modo", "al_momento")
    conn.commit()
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_RESUMEN_PETICIONES)["status"] == "completed"
    assert llamadas == [scheduler.TASK_RESUMEN_PETICIONES] * 2


def test_el_resumen_desactivado_sigue_descartando_lo_apuntado(conn):
    """The reason it doesn't skip with something noted: the real run empties the list."""
    request_digest.apuntar(conn, [1, 2])
    assert request_digest.nothing_to_send(conn) is None
    assert request_digest.enviar_resumen(conn)[0] == "completed"
    assert request_digest._pendientes(conn) == []
    assert request_digest.nothing_to_send(conn) == "El resumen diario está desactivado (Ajustes → Notificaciones)"


def test_una_comprobacion_que_falla_no_impide_que_la_tarea_corra(conn, ejecutores, monkeypatch):
    llamadas, _ = ejecutores

    def rota(_conn):
        raise RuntimeError("base de datos rota")

    monkeypatch.setattr(scheduler, "_SIN_TRABAJO", {scheduler.TASK_INTAKE: rota})
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_INTAKE)["status"] == "completed"
    assert llamadas == [scheduler.TASK_INTAKE]


def test_la_tarea_sin_trabajo_se_vuelve_a_mirar_en_su_turno(conn, ejecutores):
    """The tick claims it like any other: a skipped turn doesn't take it out of the schedule."""
    llamadas, _ = ejecutores
    conn.execute("UPDATE scheduled_tasks SET next_run_at = '2000-01-01T00:00:00+00:00' WHERE task_key = ?",
                 (scheduler.TASK_INTAKE,))
    conn.commit()
    assert scheduler.TASK_INTAKE in scheduler.claim_due_tasks(conn)
    scheduler.run_scheduled_task(conn, scheduler.TASK_INTAKE)
    tarea = scheduler.get_scheduled_task(conn, scheduler.TASK_INTAKE)
    assert tarea["next_run_at"] > scheduler._now_iso()
    assert llamadas == []

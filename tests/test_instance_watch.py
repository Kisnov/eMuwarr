"""La instancia de Radarr/Sonarr que vuelve a responder tras estar caída se sincroniza sola.

El servidor es el falso de `http_falso` (una instancia caída rechaza la conexión) y el reloj, el de `_ahora`."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from emuwarez_uploadrr.integrations.base import IntegrationError
from emuwarez_uploadrr.services import library, scheduler, instance_watch as vig
from emuwarez_uploadrr.services.settings import set_setting

from tests import arr_falso
from tests.arr_falso import RADARR, _peli
from tests.http_falso import falla_conexion, respuesta

# Las fixtures de arr_falso (la autouse, solo para que actúe) se ven desde este módulo.
arr, conn, _progreso_aparte = arr_falso.arr, arr_falso.conn, arr_falso._progreso_aparte


@pytest.fixture(autouse=True)
def _estado_aparte(monkeypatch):
    """El estado de la vigilancia es del módulo: que un test no deje nada al siguiente."""
    monkeypatch.setattr(vig, "_was_responding", {})
    monkeypatch.setattr(vig, "_pending_recovery", set())
    monkeypatch.setattr(vig, "_synced_at", {})
    monkeypatch.setattr(vig, "_last_look", {})
    monkeypatch.setattr(library.sync, "_LIB_SYNC_PROGRESS", dict(library.sync._LIB_SYNC_PROGRESS))


class Reloj:
    def __init__(self) -> None:
        self.ahora = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def avanza(self, minutos: float) -> None:
        self.ahora += timedelta(minutes=minutos)


@pytest.fixture
def reloj(monkeypatch):
    r = Reloj()
    monkeypatch.setattr(vig, "_now", lambda: r.ahora)
    return r


@pytest.fixture
def instancias(http_falso):
    """Qué instancias responden: {"radarr": True, "sonarr": False}. Las caídas rechazan la conexión."""
    vivas = {"radarr": True, "sonarr": True}

    def atiende(request):
        return respuesta(200, json={"version": "5.0"}) if vivas[request.url.host] else falla_conexion()

    http_falso.responde(atiende)
    return vivas


@pytest.fixture
def sincronizaciones(monkeypatch):
    """Las instancias que sincroniza la vigilancia, por nombre, con la sincronización de verdad por debajo."""
    llamadas: list[str] = []
    real = library.sync.sync_instance

    def espia(conn, instance, **kw):
        llamadas.append(instance.name)
        return real(conn, instance, **kw)

    monkeypatch.setattr(library.sync, "sync_instance", espia)
    return llamadas


def test_goes_down_comes_back_and_syncs_once(conn, arr, instancias, reloj, sincronizaciones):
    arr["peliculas"] = [_peli(1, "Matrix", 603)]
    assert vig.watch_instances(conn)[0] == "completed"
    assert sincronizaciones == []

    instancias["radarr"] = False
    estado, resumen = vig.watch_instances(conn)
    assert (estado, sincronizaciones) == ("completed", [])
    assert "1 sin responder" in resumen
    assert "(s)" not in resumen  # plural de verdad: «2 instancias comprobadas»

    instancias["radarr"] = True
    _, resumen = vig.watch_instances(conn)
    assert sincronizaciones == ["Radarr"]
    assert "sincronizada al volver: Radarr" in resumen
    assert conn.execute("SELECT COUNT(*) FROM library_items WHERE instance_id = ?", (RADARR,)).fetchone()[0] == 1

    # Ya responde: las miradas siguientes no vuelven a sincronizar.
    vig.watch_instances(conn)
    vig.watch_instances(conn)
    assert sincronizaciones == ["Radarr"]


def test_an_instance_that_hangs_again_halfway_stays_pending(conn, arr, instancias, reloj, monkeypatch):
    """The rest was not even asked for, so it is synced again once the cooldown is over, and not said to be done."""
    pedidas = []

    def cortada(_conn, _id, **_kw):
        pedidas.append(reloj.ahora)
        if len(pedidas) == 1:
            raise library.sync.SincronizacionParcial("3 serie(s) sin sincronizar", 0, 0, cut_short=True)

    monkeypatch.setattr(library, "sync_instance_con_candado", cortada)
    instancias["radarr"] = False
    vig.watch_instances(conn)
    reloj.avanza(5)
    instancias["radarr"] = True
    estado, resumen = vig.watch_instances(conn)
    assert estado == "failed" and "3 serie(s)" in resumen
    reloj.avanza(1)
    vig.watch_instances(conn)
    assert len(pedidas) == 1  # within the cooldown
    reloj.avanza(vig.COOLDOWN.total_seconds() / 60)
    assert vig.watch_instances(conn)[0] == "completed" and len(pedidas) == 2


def test_down_that_stays_down_does_not_sync(conn, arr, instancias, reloj, sincronizaciones):
    vig.watch_instances(conn)
    instancias["sonarr"] = False
    for _ in range(3):
        vig.watch_instances(conn)
    assert sincronizaciones == []


def test_first_look_does_not_sync_whether_instance_is_up_or_down(conn, arr, instancias, reloj, sincronizaciones):
    instancias["sonarr"] = False
    vig.watch_instances(conn)
    assert sincronizaciones == []


def test_instance_already_down_at_first_look_syncs_when_it_returns(
        conn, arr, instancias, reloj, sincronizaciones):
    """Es el caso de reiniciar la aplicación con la instancia apagada y encenderla después."""
    instancias["sonarr"] = False
    vig.watch_instances(conn)
    instancias["sonarr"] = True
    vig.watch_instances(conn)
    assert sincronizaciones == ["Sonarr"]


@pytest.mark.parametrize("host", ["radarr", "sonarr"])
def test_recovery_waits_out_cooldown_without_another_outage(conn, arr, instancias, reloj, sincronizaciones, host):
    paso = vig.COOLDOWN.total_seconds() / (3 * 60)
    vig.watch_instances(conn)
    for _ in range(2):
        instancias[host] = False
        vig.watch_instances(conn)
        instancias[host] = True
        vig.watch_instances(conn)
        reloj.avanza(paso)
    assert vig.watch_instances(conn) == ("completed", "2 instancias comprobadas, 0 sin responder")
    assert vig.down_instances(conn) == []
    assert sincronizaciones == [host.capitalize()]

    reloj.avanza(paso * 2)
    vig.watch_instances(conn)
    assert sincronizaciones == [host.capitalize()] * 2
    reloj.avanza(vig.COOLDOWN.total_seconds() / 60 + 1)
    vig.watch_instances(conn)
    assert sincronizaciones == [host.capitalize()] * 2


@pytest.mark.parametrize("stop", ["instance", "setting", "setting_watch", "all_instances"])
def test_disabling_discards_pending_recovery(conn, arr, instancias, reloj, sincronizaciones, stop):
    vig.watch_instances(conn)
    for _ in range(2):
        instancias["radarr"] = False
        vig.watch_instances(conn)
        instancias["radarr"] = True
        vig.watch_instances(conn)
    assert sincronizaciones == ["Radarr"]

    if stop == "instance":
        conn.execute("UPDATE instances SET enabled = 0 WHERE id = ?", (RADARR,))
        vig.watch_instances(conn)
        conn.execute("UPDATE instances SET enabled = 1 WHERE id = ?", (RADARR,))
    elif stop in {"setting", "setting_watch"}:
        set_setting(conn, "biblioteca.sincronizar_al_volver", "false")
        if stop == "setting_watch":
            status, _ = vig.watch_instances(conn)
            assert status == "skipped"
        else:
            assert vig.nothing_to_watch(conn) == "Desactivado en Configuración"
        set_setting(conn, "biblioteca.sincronizar_al_volver", "true")
    else:
        conn.execute("UPDATE instances SET enabled = 0")
        assert vig.nothing_to_watch(conn) == "No hay instancias de Radarr o Sonarr activas"
        conn.execute("UPDATE instances SET enabled = 1")
    reloj.avanza(vig.COOLDOWN.total_seconds() / 60 + 1)
    vig.watch_instances(conn)
    assert sincronizaciones == ["Radarr"]


def test_with_a_sync_running_it_skips_and_retries_on_the_next(
        conn, arr, instancias, reloj, sincronizaciones):
    vig.watch_instances(conn)
    instancias["radarr"] = False
    vig.watch_instances(conn)
    instancias["radarr"] = True

    with library._lib_sync_guard():
        estado, _ = vig.watch_instances(conn)
        assert vig._was_responding[RADARR]
        assert vig.down_instances(conn) == []
    assert sincronizaciones == []
    assert estado == "completed"

    vig.watch_instances(conn)
    assert sincronizaciones == ["Radarr"]


def test_two_instances_returning_together_sync_one_after_the_other(conn, arr, instancias, reloj, sincronizaciones):
    vig.watch_instances(conn)
    instancias.update(radarr=False, sonarr=False)
    vig.watch_instances(conn)
    instancias.update(radarr=True, sonarr=True)
    vig.watch_instances(conn)
    assert sorted(sincronizaciones) == ["Radarr", "Sonarr"]


def test_down_instance_deletes_nothing_from_its_library(conn, arr, instancias, reloj, sincronizaciones):
    arr["peliculas"] = [_peli(1, "Matrix", 603), _peli(2, "Dune", 438631)]
    library.sync_instance(conn, arr_falso.get_instance(conn, RADARR))
    antes = conn.execute("SELECT COUNT(*) FROM library_items WHERE instance_id = ?", (RADARR,)).fetchone()[0]
    assert antes == 2

    # Cae: la vigilancia solo mira, no toca la biblioteca.
    vig.watch_instances(conn)
    instancias["radarr"] = False
    vig.watch_instances(conn)
    assert conn.execute("SELECT COUNT(*) FROM library_items WHERE instance_id = ?", (RADARR,)).fetchone()[0] == antes

    # Vuelve, pero su listado falla (un 5xx al sincronizar): la sincronización falla y tampoco borra.
    instancias["radarr"] = True
    arr["peliculas"] = IntegrationError("HTTP 503")
    estado, resumen = vig.watch_instances(conn)
    assert sincronizaciones == ["Radarr"]
    assert estado == "failed" and "Radarr" in resumen
    assert conn.execute("SELECT COUNT(*) FROM library_items WHERE instance_id = ?", (RADARR,)).fetchone()[0] == antes


def test_disabled_in_settings_makes_no_calls(conn, arr, instancias, reloj, sincronizaciones, http_falso):
    set_setting(conn, "biblioteca.sincronizar_al_volver", "false")
    conn.commit()
    assert vig.watch_instances(conn) == ("skipped", "Desactivado en Configuración")
    assert http_falso.peticiones == []


def test_instance_disabled_then_reenabled_starts_from_scratch(conn, arr, instancias, reloj, sincronizaciones):
    vig.watch_instances(conn)
    instancias["radarr"] = False
    vig.watch_instances(conn)
    conn.execute("UPDATE instances SET enabled = 0 WHERE id = ?", (RADARR,))
    conn.commit()
    vig.watch_instances(conn)
    assert RADARR not in vig._was_responding

    conn.execute("UPDATE instances SET enabled = 1 WHERE id = ?", (RADARR,))
    conn.commit()
    instancias["radarr"] = True
    vig.watch_instances(conn)  # first look again
    assert sincronizaciones == []


def test_check_is_the_connection_test_with_a_short_timeout(conn, arr, instancias, reloj, http_falso):
    vig.watch_instances(conn)
    assert sorted(http_falso.urls) == ["http://radarr/api/v3/system/status", "http://sonarr/api/v3/system/status"]
    assert http_falso.ultima.extensions["timeout"]["read"] == vig.CHECK_TIMEOUT


def test_malformed_url_means_no_response_and_does_not_stop_watching_others(conn, arr, instancias, reloj, monkeypatch):
    original = vig.arr_request

    def rota(metodo, url, *args, **kwargs):
        if "sonarr" in url:
            raise ValueError("URL mal formada")
        return original(metodo, url, *args, **kwargs)

    monkeypatch.setattr(vig, "arr_request", rota)
    vig.watch_instances(conn)
    assert sorted(vig._was_responding.values()) == [False, True]


@pytest.mark.parametrize("fallo", [lambda: respuesta(500), lambda: respuesta(401), lambda: falla_conexion()])
def test_5xx_bad_key_or_refused_connection_means_no_response(conn, arr, http_falso, fallo):
    http_falso.responde(fallo())
    instancia = arr_falso.get_instance(conn, RADARR)
    assert vig._responds(instancia) is False


def test_is_a_scheduled_task_every_5_minutes_and_does_not_fill_history(conn, arr, instancias, reloj, sincronizaciones):
    tarea = scheduler.get_scheduled_task(conn, scheduler.TASK_INSTANCE_WATCH)
    assert (tarea["name"], tarea["interval_minutes"], tarea["manual_allowed"]) == ("Vigilar instancias", 5, 1)

    resultado = scheduler.run_scheduled_task(conn, scheduler.TASK_INSTANCE_WATCH)
    assert resultado["status"] == "completed"
    assert conn.execute("SELECT COUNT(*) FROM task_runs").fetchone()[0] == 0


def test_down_instances_come_with_their_last_sync(conn, arr, instancias, reloj, sincronizaciones):
    arr["peliculas"] = [_peli(1, "Matrix", 603)]
    library.sync_instance(conn, arr_falso.get_instance(conn, RADARR))
    vig.watch_instances(conn)
    assert vig.down_instances(conn) == []

    instancias["radarr"] = False
    vig.watch_instances(conn)
    caidas = vig.down_instances(conn)
    assert [(c["id"], c["tipo"]) for c in caidas] == [(RADARR, "radarr")]
    assert caidas[0]["ultima_sincronizacion"] is not None
    # When the watch looked, on the server's clock: Instancias weighs it against later tests and syncs.
    assert caidas[0]["checked_at"] == vig._now().isoformat(timespec="seconds")

    instancias["radarr"] = True
    vig.watch_instances(conn)
    assert vig.down_instances(conn) == []


def test_with_watch_task_off_no_instance_is_reported_down(conn, arr, instancias, reloj, sincronizaciones):
    vig.watch_instances(conn)
    instancias["radarr"] = False
    vig.watch_instances(conn)
    assert vig.down_instances(conn)
    conn.execute("UPDATE scheduled_tasks SET enabled = 0 WHERE task_key = ?", (scheduler.TASK_INSTANCE_WATCH,))
    assert vig.down_instances(conn) == []


def test_down_with_another_sync_running_is_not_reported_down(conn, arr, instancias, reloj, sincronizaciones):
    """La vigilancia aplaza la sincronización de la que vuelve si hay otra en marcha, pero la instancia responde."""
    vig.watch_instances(conn)
    instancias["radarr"] = False
    vig.watch_instances(conn)
    instancias["radarr"] = True
    with library._lib_sync_guard():
        vig.watch_instances(conn)
    assert vig.down_instances(conn) == []


def test_stale_look_does_not_claim_it_is_down(conn, arr, instancias, reloj, sincronizaciones):
    instancias["radarr"] = False
    vig.watch_instances(conn)
    assert len(vig.down_instances(conn)) == 1
    reloj.avanza(5 * vig.LOOK_VALID_ROUNDS + 1)
    assert vig.down_instances(conn) == []


def test_with_watch_off_nothing_is_said_about_instances(conn, arr, instancias, reloj, sincronizaciones):
    instancias["radarr"] = False
    vig.watch_instances(conn)
    set_setting(conn, "biblioteca.sincronizar_al_volver", "false")
    conn.commit()
    assert vig.down_instances(conn) == []


def test_disabled_instance_is_not_listed_among_down(conn, arr, instancias, reloj, sincronizaciones):
    instancias["radarr"] = False
    vig.watch_instances(conn)
    conn.execute("UPDATE instances SET enabled = 0 WHERE id = ?", (RADARR,))
    conn.commit()
    assert vig.down_instances(conn) == []

"""Sincroniza una instancia de Radarr/Sonarr en cuanto vuelve a responder.

Las instancias de subida se encienden solo para subir y están apagadas días: justo al encenderlas se quiere la
biblioteca al día, no dentro de media hora. Cada pocos minutos (tarea programada `vigilar-instancias`) se pregunta a
cada instancia activa lo mismo que la prueba de conexión (`/system/status`), con un plazo corto. Al volver a responder,
la sincronización queda pendiente hasta que pase el enfriamiento y no haya otra en marcha.

El último estado de cada instancia vive en memoria y no en la base de datos, a propósito: tras reiniciar la aplicación
cada instancia es una primera mirada, que solo apunta cómo está. Guardado en `app_state`, un reinicio con una
instancia apagada la daría por «vuelta» al encenderla y no habría forma de distinguirlo de una caída real; y con
varias, el reinicio lanzaría una sincronización en cadena. Lo que se pierda en el reinicio lo recoge la tarea
periódica de sincronizar bibliotecas.
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta, timezone

from ..i18n import t
from ..integrations.arr_base import arr_request, join_api_path
from ..integrations.base import texto_de_error
from ..models import InstanceConfig
from .instances import list_instances
from .settings import leer_ajuste

logger = logging.getLogger("emuwarez.vigilancia")

# Cada comprobación es una llamada barata: si no contesta en esto, la instancia no responde.
CHECK_TIMEOUT = 5
# Una instancia que se enciende y se apaga sin parar no sincroniza más de una vez en este tiempo.
COOLDOWN = timedelta(minutes=15)

# Id de instancia -> si respondía en la última mirada. Sin entrada: aún no se ha mirado.
_was_responding: dict[int, bool] = {}
# Instances that recovered but have not started their recovery sync yet.
_pending_recovery: set[int] = set()
# Id de instancia -> cuándo se lanzó su última sincronización por haber vuelto.
_synced_at: dict[int, datetime] = {}
# Id de instancia -> (si respondió, cuándo se miró) en la última mirada. Es lo que enseña el Panel.
_last_look: dict[int, tuple[bool, datetime]] = {}
# Una mirada más vieja que tres vueltas de la tarea ya no dice cómo está la instancia (tarea apagada o parada).
LOOK_VALID_ROUNDS = 3


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _responds(instance: InstanceConfig) -> bool:
    """La misma llamada que la prueba de conexión de Radarr y Sonarr. Un fallo, sea cual sea (conexión rechazada,
    plazo, 5xx, clave mala), es que no responde."""
    try:
        arr_request("GET", join_api_path(instance.url, "system/status"), instance.api_key, timeout=CHECK_TIMEOUT)
    except Exception:  # noqa: BLE001 — una URL mal formada tampoco responde y no puede cortar la vigilancia de las demás
        return False
    return True


def _forget_looks() -> None:
    _was_responding.clear()
    _last_look.clear()
    _pending_recovery.clear()


def nothing_to_watch(conn: sqlite3.Connection) -> "str | None":
    """Why the «vigilar-instancias» task has nothing to do (it is off in Configuración, or no Radarr/Sonarr instance is
    active), else None. The scheduler asks this before running it. With no active instance what was seen is forgotten,
    like `watch_instances` does: one turned on later starts from a first look."""
    if not leer_ajuste(conn, "sincronizar_al_volver_instancia"):
        _forget_looks()
        return t("Desactivado en Configuración")
    if list_instances(conn, enabled_only=True, solo_arr=True):
        return None
    _forget_looks()
    return t("No hay instancias de Radarr o Sonarr activas")


def watch_instances(conn: sqlite3.Connection) -> tuple[str, str]:
    """Mira cada instancia activa y sincroniza la que acaba de volver. Devuelve (estado, resumen) de la tarea."""
    from .library import SincronizacionParcial, SyncAlreadyRunning, sync_instance_con_candado

    if not leer_ajuste(conn, "sincronizar_al_volver_instancia"):
        _forget_looks()
        return "skipped", t("Desactivado en Configuración")
    instances = list_instances(conn, enabled_only=True, solo_arr=True)
    active = {i.id for i in instances}
    # Una instancia que se desactiva o se borra y vuelve después empieza de cero: su primera mirada no sincroniza.
    for id_ in set(_was_responding) - active:
        del _was_responding[id_]
    for id_ in set(_last_look) - active:
        del _last_look[id_]
    _pending_recovery.intersection_update(active)

    synced: list[str] = []
    failures: list[str] = []
    down = 0
    for inst in instances:
        responds = _responds(inst)
        _last_look[inst.id] = (responds, _now())
        was_down = _was_responding.get(inst.id) is False
        _was_responding[inst.id] = responds
        if not responds:
            down += 1
            continue
        if was_down:
            _pending_recovery.add(inst.id)
        if inst.id not in _pending_recovery:
            continue
        last = _synced_at.get(inst.id)
        if last is not None and _now() - last < COOLDOWN:
            continue
        logger.info("%s «%s» vuelve a responder: se sincroniza", inst.type.capitalize(), inst.name)
        try:
            sync_instance_con_candado(conn, inst.id)
        except SyncAlreadyRunning:
            continue
        except SincronizacionParcial as exc:
            if exc.cut_short:  # hung again halfway: it stays pending, for after the cooldown
                failures.append(f"{inst.name}: {texto_de_error(exc, inst.api_key)}")
                _synced_at[inst.id] = _now()
                continue
            synced.append(inst.name)  # the rest did sync
        except Exception as exc:  # noqa: BLE001 — se cuenta en el resumen; la tarea periódica lo reintenta
            failures.append(f"{inst.name}: {texto_de_error(exc, inst.api_key)}")
            logger.warning("No se pudo sincronizar «%s» al volver: %s", inst.name,
                           texto_de_error(exc, inst.api_key))
        else:
            synced.append(inst.name)
        _pending_recovery.discard(inst.id)
        _synced_at[inst.id] = _now()

    n = len(instances)
    summary = (t("1 instancia comprobada, {down} sin responder", down=down) if n == 1
               else t("{n} instancias comprobadas, {down} sin responder", n=n, down=down))
    if synced:
        summary += t("; sincronizada al volver: {nombres}", nombres=", ".join(synced))
    if failures:
        return "failed", summary + "; error: " + "; ".join(failures)
    return "completed", summary


def down_instances(conn: sqlite3.Connection) -> list[dict]:
    """Las instancias activas que no respondían en la última mirada de la vigilancia, con cuándo se sincronizó por
    última vez su biblioteca. Solo cuenta lo visto hace poco: sin vigilancia (apagada en Configuración, o la tarea
    parada) no se sabe cómo están y no se afirma nada."""
    if not leer_ajuste(conn, "sincronizar_al_volver_instancia"):
        return []
    from .scheduler import TASK_INSTANCE_WATCH, get_scheduled_task
    task = get_scheduled_task(conn, TASK_INSTANCE_WATCH)
    if not task["enabled"]:
        return []
    validity = timedelta(minutes=task["interval_minutes"] * LOOK_VALID_ROUNDS)
    down = []
    for inst in list_instances(conn, enabled_only=True, solo_arr=True):
        look = _last_look.get(inst.id)
        if look is None or look[0] or _now() - look[1] > validity:
            continue
        seen_at = conn.execute(
            "SELECT MAX(last_seen_at) AS ultima FROM library_items WHERE instance_id = ?", (inst.id,),
        ).fetchone()
        down.append({
            "id": inst.id, "nombre": inst.name, "tipo": inst.type,
            "ultima_sincronizacion": seen_at["ultima"],
            # When the watch saw it fail (server time): Instancias weighs it against later tests and syncs.
            "checked_at": look[1].isoformat(timespec="seconds"),
        })
    return down

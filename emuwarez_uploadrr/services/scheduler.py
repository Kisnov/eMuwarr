"""Automatic background tasks scheduler — Phase 11D.

No external scheduler library (no APScheduler/cron) — this is a lightweight
in-process mechanism:
- `scheduled_tasks` table (database.py) tracks interval/last-run/next-run
  bookkeeping for a small, fixed set of task_keys.
- `claim_due_tasks()` + `run_scheduled_task()` are plain, synchronous,
  thread-safe (each caller uses its own sqlite3 connection) functions.
- The actual periodic trigger lives in `web/app.py`'s FastAPI lifespan,
  which calls `tick_due_tasks()` via `asyncio.to_thread(...)` every ~60s so
  a slow sync never blocks the event loop. This module has zero asyncio
  dependency itself, so it's trivially unit-testable synchronously.

Reuses existing sync functions/logging wherever they already exist:
- library sync reuses services.library.sync_all() (already logs to
  task_runs under the name "sync-library").
- full catalogue sync (every tracker with a key) reuses services.emu_catalog.start_emu_sync_background(mode="full");
  with an upload running it is skipped and retried on the next tick.
- request sync (every tracker with a key) reuses services.requests.sync_emu_requests()
  (already logs to task_runs under "sync-emu-requests", and already
  enforces the 1-hour minimum via can_sync_requests()).
"""
from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading
import time as monotonic_clock
from datetime import datetime, time, timedelta, timezone, tzinfo
from typing import Callable, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..i18n import N_, language, t
from ..integrations.base import texto_de_error
from .background_runs import AlreadyRunning, BackgroundRuns, Finish
from .events import EVENT_TASK, EVENT_TASK_SKIPPED, EVENT_TASK_STARTED, publish
from .structured_log import duration_ms, log_event

logger = logging.getLogger("emuwarez.scheduler")

TASK_LIBRARY_SYNC = "sync-library"
TASK_EMU_SYNC = "sync-emu-requests"
TASK_EMU_CATALOG_FULL = "sync-emu-catalog-full"
TASK_EMU_CATALOG_NEW = "sync-emu-catalog-new"
TASK_CHECK_VERSION = "check-version"
TASK_BACKUP = "backup-config"
TASK_MAINTENANCE = "mantenimiento"
TASK_INSTANCE_WATCH = "vigilar-instancias"
TASK_EMU_CUENTA = "leer-cuenta-emu"
TASK_EMU_MIS_SUBIDAS = "leer-mis-subidas-emu"
TASK_SCREENSHOTS = "comprobar-capturas"
TASK_SEEDING = "vigilar-seeding"
# An executor's status for "another run of this task is still going": nothing about the task's schedule changes.
ALREADY_RUNNING = "already_running"
TASK_RESUMEN_PETICIONES = "resumen-peticiones"
TASK_CARPETAS = "identificar-carpetas"
TASK_INTAKE = "vigilar-carpetas-entrada"

# task_key, name, description, default_interval_minutes, min_interval_minutes, manual_allowed, run_at (HH:MM o None)
MONTHLY_MINUTES = 43200  # 30 days

DEFAULT_TASKS: list[tuple[str, str, str, int, int, int, Optional[str]]] = [
    (
        TASK_LIBRARY_SYNC,
        N_("Sincronizar bibliotecas"),
        N_("Sincroniza las bibliotecas desde las instancias Radarr/Sonarr configuradas."),
        30, 15, 1, None,
    ),
    (
        TASK_EMU_SYNC,
        N_("Sincronizar peticiones"),
        N_("Descarga las peticiones abiertas de cada tracker con clave, y las cruza con tu biblioteca. Una vez al día, para gastar pocas llamadas de la API."),
        1440, 60, 1, None,
    ),
    (
        TASK_EMU_CATALOG_FULL,
        N_("Sincronizar catálogo (completo)"),
        N_("Vuelve a descargar todo el catálogo de cada tracker con clave, lo único que detecta los torrents borrados del tracker. Una vez al mes: los nuevos ya entran cada día."),
        MONTHLY_MINUTES, 1440, 1, None,
    ),
    (
        TASK_EMU_CATALOG_NEW,
        N_("Sincronizar catálogo (nuevo)"),
        N_("Lee solo los torrents nuevos del catálogo de cada tracker con clave, y los que un moderador aprobó tarde: unas pocas llamadas de la API por tracker. Los borrados los ve la completa."),
        1440, 60, 1, None,
    ),
    (
        TASK_CARPETAS,
        N_("Identificar carpetas manuales"),
        N_("Identifica en TMDb lo que hay en tus carpetas manuales: por el id que lleve el nombre o el .nfo ({tmdb-…}, [imdbid-tt…]), y si no, buscando el título para que confirmes la propuesta. Con miles de títulos lo reparte en pasadas de dos minutos seguidas, y arranca sola al escanear una carpeta con títulos nuevos."),
        60, 15, 1, None,
    ),
    (
        TASK_INTAKE,
        N_("Vigilar carpetas de entrada"),
        N_("Mira cada pocos minutos las carpetas manuales marcadas como de entrada. Un fichero nuevo, cuando ya no cambia de tamaño, se escanea, se identifica y se comprueba para sus trackers, y te avisa cuando está listo para subir (o lo encola, si la carpeta sube sola)."),
        5, 5, 1, None,
    ),
    (
        TASK_INSTANCE_WATCH,
        N_("Vigilar instancias"),
        N_("Comprueba cada pocos minutos si Radarr y Sonarr responden y sincroniza la instancia que vuelve tras estar apagada."),
        5, 5, 1, None,
    ),
    (
        TASK_EMU_CUENTA,
        N_("Leer tu cuenta"),
        N_("Lee tu perfil de eMuwarez y de cada otro tracker con clave (una llamada a la API por tracker) para que Estadísticas tenga el dato de cada día aunque no abras la interfaz. Si el Panel ya lo leyó hace menos de una hora, no vuelve a llamar."),
        60, 60, 1, None,
    ),
    (
        TASK_EMU_MIS_SUBIDAS,
        N_("Leer tus subidas"),
        N_("Lee los seeders, leechers y veces completada de tus subidas en eMuwarez y en cada otro tracker con clave, para Estadísticas: una llamada a la API por cada 100 subidas. No corre con una subida en marcha."),
        360, 180, 1, None,
    ),
    (
        TASK_SCREENSHOTS,
        N_("Comprobar capturas"),
        N_("Pide una vez cada captura alojada de tus subidas terminadas y avisa de las que ya no se ven (el host la borró o cerró). «Subir también a…» no reutiliza capturas caídas."),
        10080, 1440, 1, None,
    ),
    (
        TASK_SEEDING,
        N_("Vigilar el seeding"),
        N_("Mira en qBittorrent si alguna subida tuya ha dejado de sembrarse porque faltan sus archivos o dan error, y avisa una sola vez si sigue así en la lectura siguiente. No llama a ningún tracker."),
        60, 15, 1, None,
    ),
    (
        TASK_RESUMEN_PETICIONES,
        N_("Resumen de peticiones"),
        N_("Con «Un resumen al día» en Ajustes → Notificaciones, manda a Discord y Telegram un solo mensaje con las peticiones que ya puedes rellenar, cada una con su enlace para subirla. No llama a ningún tracker."),
        1440, 60, 1, "10:00",
    ),
    (
        TASK_CHECK_VERSION,
        N_("Comprobar versión"),
        N_("Consulta si hay una imagen más nueva publicada y avisa una sola vez por versión."),
        60, 60, 1, None,
    ),
    (
        TASK_BACKUP,
        N_("Copia de seguridad"),
        N_("Guarda una copia de la configuración y la base de datos (sin claves, salvo que lo actives aquí) y retira las automáticas más antiguas. Las manuales y las subidas no se tocan."),
        1440, 60, 1, "03:30",
    ),
    (
        TASK_MAINTENANCE,
        N_("Mantenimiento"),
        N_("Limpia lo antiguo (historial de tareas, registro de subidas ya terminadas, avisos leídos, capturas y temporales de subidas) y optimiza la base de datos. No toca las subidas ni lo que enlazan."),
        1440, 60, 1, "04:00",
    ),
]

# Las opciones (ajustes numéricos) que cada tarea enseña en Tareas; las define maintenance_service.
OPCIONES_DE_TAREA: dict[str, tuple[str, ...]] = {
    TASK_BACKUP: ("copias.conservar", "copias.incluir_claves"),
    TASK_MAINTENANCE: (
        "mantenimiento.dias_tareas", "mantenimiento.dias_registros",
        "mantenimiento.lineas_registro", "mantenimiento.dias_avisos", "mantenimiento.dias_tmp",
    ),
}


class UnknownTask(ValueError):
    """No scheduled task has that key (the API answers 404)."""

    def __init__(self, task_key: str):
        super().__init__(t("Tarea desconocida: {task}", task=task_key))


_HORA_FIJA = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

# Task keys that used to be scheduled but were removed — pruned on seed so they
# stop appearing in the Tareas page.
OBSOLETE_TASKS: list[str] = []
# Tasks whose first run waits their interval: the daily «only new» read came with an update right after a full read.
WAIT_FIRST_INTERVAL: frozenset[str] = frozenset({TASK_EMU_CATALOG_NEW})
_OLD_FULL_CATALOG_INTERVAL = 10080
FULL_CATALOG_MONTHLY_STATE_KEY = "scheduler.full_catalog_monthly"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().isoformat()


def zona_horaria() -> tzinfo:
    """La del servidor: TZ, o Europe/Madrid si no está o no existe en este sistema."""
    for nombre in (os.environ.get("TZ"), "Europe/Madrid"):
        if nombre:
            try:
                return ZoneInfo(nombre)
            except (ZoneInfoNotFoundError, ValueError, OSError):
                continue
    return datetime.now().astimezone().tzinfo or timezone.utc


def nombre_zona_horaria() -> str:
    zona = zona_horaria()
    return getattr(zona, "key", None) or str(zona)


def siguiente_a_hora_fija(run_at: str, desde: datetime, zona: Optional[tzinfo] = None) -> datetime:
    """La primera vez, estrictamente posterior a `desde`, que el reloj de `zona` marca HH:MM (en UTC)."""
    zona = zona or zona_horaria()
    desde = desde.astimezone(timezone.utc)
    hh, mm = (int(x) for x in run_at.split(":"))
    hoy = desde.astimezone(zona).date()
    for dia in (hoy, hoy + timedelta(days=1)):
        candidata = datetime.combine(dia, time(hh, mm), tzinfo=zona).astimezone(timezone.utc)
        if candidata > desde:
            break
    return candidata


def _proxima_ejecucion(task: dict, desde: datetime) -> datetime:
    if task.get("run_at"):
        return siguiente_a_hora_fija(task["run_at"], desde)
    return desde + timedelta(minutes=task["interval_minutes"])


def ensure_default_tasks(conn: sqlite3.Connection) -> None:
    """Idempotent seed — safe to call on every request."""
    for task_key, name, description, interval, min_interval, manual_allowed, run_at in DEFAULT_TASKS:
        # A task that arrives with an update waits its interval for its first run, instead of firing at startup.
        first_run = (_now() + timedelta(minutes=interval)).isoformat() if task_key in WAIT_FIRST_INTERVAL else None
        conn.execute(
            """INSERT OR IGNORE INTO scheduled_tasks
               (task_key, name, description, interval_minutes, min_interval_minutes, manual_allowed, run_at,
                next_run_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (task_key, name, description, interval, min_interval, manual_allowed, run_at, first_run),
        )
        # El nombre y la descripción son de la app y pueden cambiar entre versiones; cada cuánto corre es del usuario.
        conn.execute(
            "UPDATE scheduled_tasks SET name = ?, description = ? WHERE task_key = ? AND (name != ? OR description != ?)",
            (name, description, task_key, name, description),
        )
    _full_catalog_weekly_to_monthly(conn)
    # Prune tasks that used to be scheduled but no longer are.
    for task_key in OBSOLETE_TASKS:
        conn.execute("DELETE FROM scheduled_tasks WHERE task_key = ?", (task_key,))
    conn.commit()


def _full_catalog_weekly_to_monthly(conn: sqlite3.Connection) -> None:
    """Once: the full catalog read was weekly until the daily «only new» one came; a row still on the old default
    becomes monthly, counted from its last run. One the user set to another interval keeps it."""
    from ..database import get_state, set_state
    if get_state(conn, FULL_CATALOG_MONTHLY_STATE_KEY):
        return
    row = conn.execute("SELECT last_run_at, run_at FROM scheduled_tasks WHERE task_key = ? AND interval_minutes = ?",
                       (TASK_EMU_CATALOG_FULL, _OLD_FULL_CATALOG_INTERVAL)).fetchone()
    if row and not row["run_at"]:
        try:
            base = datetime.fromisoformat(row["last_run_at"]) if row["last_run_at"] else None
        except ValueError:
            base = None
        conn.execute("UPDATE scheduled_tasks SET interval_minutes = ? WHERE task_key = ?",
                     (MONTHLY_MINUTES, TASK_EMU_CATALOG_FULL))
        if base is not None:  # never run: its next run stays as it was
            if base.tzinfo is None:
                base = base.replace(tzinfo=timezone.utc)
            conn.execute("UPDATE scheduled_tasks SET next_run_at = ? WHERE task_key = ?",
                         ((base + timedelta(minutes=MONTHLY_MINUTES)).isoformat(), TASK_EMU_CATALOG_FULL))
    set_state(conn, FULL_CATALOG_MONTHLY_STATE_KEY, "1")


def list_scheduled_tasks(conn: sqlite3.Connection) -> list[dict]:
    ensure_default_tasks(conn)
    rows = conn.execute("SELECT * FROM scheduled_tasks ORDER BY id").fetchall()
    return [dict(r) for r in rows]


def get_scheduled_task(conn: sqlite3.Connection, task_key: str) -> Optional[dict]:
    ensure_default_tasks(conn)
    row = conn.execute("SELECT * FROM scheduled_tasks WHERE task_key = ?", (task_key,)).fetchone()
    return dict(row) if row else None


def set_task_schedule(
    conn: sqlite3.Connection, task_key: str, *, interval_minutes: Optional[int] = None, run_at: Optional[str] = None,
) -> dict:
    """Con `run_at` (HH:MM) la tarea corre cada día a esa hora; sin ella, cada `interval_minutes`."""
    task = get_scheduled_task(conn, task_key)
    if not task:
        raise UnknownTask(task_key)
    ahora = _now()
    if run_at:
        if not _HORA_FIJA.match(run_at):
            raise ValueError(t("La hora debe tener el formato HH:MM (de 00:00 a 23:59)"))
        conn.execute(
            "UPDATE scheduled_tasks SET run_at = ?, next_run_at = ?, updated_at = CURRENT_TIMESTAMP WHERE task_key = ?",
            (run_at, siguiente_a_hora_fija(run_at, ahora).isoformat(), task_key),
        )
    else:
        if interval_minutes is None:
            raise ValueError(t("Indica un intervalo o una hora fija"))
        if interval_minutes < task["min_interval_minutes"]:
            raise ValueError(t("El intervalo mínimo para esta tarea es {n} minutos", n=task["min_interval_minutes"]))
        proxima = task["next_run_at"]
        if task["run_at"]:
            # Venía de hora fija: su próxima ejecución era la de la hora, y ya no vale.
            desde = datetime.fromisoformat(task["last_run_at"]) if task["last_run_at"] else ahora
            proxima = (desde + timedelta(minutes=interval_minutes)).isoformat()
        conn.execute(
            """UPDATE scheduled_tasks SET interval_minutes = ?, run_at = NULL, next_run_at = ?,
               updated_at = CURRENT_TIMESTAMP WHERE task_key = ?""",
            (interval_minutes, proxima, task_key),
        )
    conn.commit()
    return get_scheduled_task(conn, task_key)


def set_task_interval(conn: sqlite3.Connection, task_key: str, interval_minutes: int) -> dict:
    return set_task_schedule(conn, task_key, interval_minutes=interval_minutes)


def opciones_de_tarea(conn: sqlite3.Connection, task_key: str) -> list[dict]:
    from .maintenance_service import leer_opciones
    return leer_opciones(conn, OPCIONES_DE_TAREA.get(task_key, ()))


def set_task_options(conn: sqlite3.Connection, task_key: str, valores: dict[str, int]) -> list[dict]:
    from .maintenance_service import guardar_opciones
    if not get_scheduled_task(conn, task_key):
        raise UnknownTask(task_key)
    ajenas = [k for k in valores if k not in OPCIONES_DE_TAREA.get(task_key, ())]
    if ajenas:
        raise ValueError(t("Esta tarea no tiene la opción: {option}", option=ajenas[0]))
    guardar_opciones(conn, valores)
    return opciones_de_tarea(conn, task_key)


def _run_library_sync(conn: sqlite3.Connection) -> tuple[str, str]:
    from .library import SyncAlreadyRunning, _lib_sync_guard, sync_all
    try:
        with _lib_sync_guard():
            result = sync_all(conn, include_episodes=True)
    except SyncAlreadyRunning:
        # The manual "sincronizar biblioteca" button (or another run of this
        # same task) is already in flight — sharing one active/done lifecycle
        # (see _lib_sync_guard) means they can't run concurrently. Skipping
        # this tick is harmless: the next one picks it up in min_interval_minutes.
        return "skipped", t("Ya hay una sincronización de biblioteca en marcha")
    summary = t("{imported} elementos importados, {missing} no disponibles",
                imported=result["imported"], missing=result["missing"])
    # «con error» counts the instances not read at all, like Instancias' «N con error»; one read in part is named
    # apart. An older result without the split counts every error as before.
    failed = result.get("failed", len(result.get("errors") or []))
    partial = result.get("partial", 0)
    if failed:
        summary += " " + (t("(1 instancia con error)") if failed == 1 else t("({n} instancias con error)", n=failed))
    if partial:
        summary += " " + (t("(1 instancia leída en parte)") if partial == 1
                          else t("({n} instancias leídas en parte)", n=partial))
    return result.get("status", "completed"), summary


def _tamano_legible(n_bytes: int) -> str:
    """The size as the interface shows it (the frontend's formatBytes): «37,2 KB» in Spanish, «37.2 KB» in English."""
    valor = float(n_bytes)
    unidades = ["B", "KB", "MB", "GB", "TB"]
    i = 0
    while valor >= 1024 and i < len(unidades) - 1:
        valor /= 1024
        i += 1
    numero = f"{valor:.1f}"
    return (numero if language() == "en" else numero.replace(".", ",")) + f"\u00a0{unidades[i]}"


def _run_emu_sync(conn: sqlite3.Connection) -> tuple[str, str]:
    from .requests import sync_emu_requests
    result = sync_emu_requests(conn, force=False)
    if result.get("status") == "throttled":
        return "skipped", t("Esperando {s}s (mínimo 1 hora entre sincronizaciones)", s=result.get("wait_seconds", 0))
    if result.get("status") == "busy":
        return "busy", str(result["message"])
    resumen = t("{imported} peticiones importadas, {matched} cruces",
                imported=result.get("imported", 0), matched=result.get("matched", 0))
    # A tracker that failed shows on the task's card, as in _run_emu_cuenta; what the others gave is saved.
    fallos = result.get("failures")
    return ("failed", f"{fallos}. {resumen}") if fallos else ("completed", resumen)


def _run_emu_catalog_full(conn: sqlite3.Connection) -> tuple[str, str]:
    return _run_emu_catalog(conn, "full")


def _run_emu_catalog_new(conn: sqlite3.Connection) -> tuple[str, str]:
    return _run_emu_catalog(conn, "incremental")


def _run_emu_catalog(conn: sqlite3.Connection, mode: str) -> tuple[str, str]:
    from .emu_catalog import start_emu_sync_background
    result = start_emu_sync_background(mode=mode)
    completa = mode == "full"
    # Con otra del catálogo en marcha no lanza nada (el botón se engancha a esa): la completa espera.
    if result.get("ya_en_marcha"):
        return "busy", t("Ya hay una sincronización del catálogo en marcha")
    if result.get("status") == "throttled":
        espera = result.get("wait_seconds", 0)
        # The third value asks for a retry once the throttle lifts, not a whole interval later.
        return "skipped", (t("Esperando {s}s (mínimo 1 día entre descargas completas)", s=espera) if completa
                           else t("Esperando {s}s (mínimo 1 hora entre sincronizaciones)", s=espera)), espera
    if result.get("status") == "busy":
        return "busy", str(result["message"])
    return "completed", (t("Descarga completa del catálogo lanzada en segundo plano") if completa
                         else t("Lectura de lo nuevo del catálogo lanzada en segundo plano"))


def _run_instance_watch(conn: sqlite3.Connection) -> tuple[str, str]:
    # Sin fila en task_runs: cada 5 minutos llenaría «Últimas tareas ejecutadas».
    from .instance_watch import watch_instances
    return watch_instances(conn)


def _run_identificar_carpetas(conn: sqlite3.Connection) -> tuple[str, str, Optional[float]]:
    # No task_runs row, like vigilar-instancias: with nothing to identify there's nothing to record («Ver logs» shows
    # its last run instead: SIN_HISTORIAL). The third value is run_scheduled_task's retry_after: 0 when titles are
    # left (the next pass a minute later), None for the usual interval.
    from .library.carpeta import identificar_pendientes
    r = identificar_pendientes(conn)
    if r["estado"] == "sin_clave":
        if not r["quedan"]:
            return "completed", t("No hay nada por identificar en las carpetas manuales"), None
        return "skipped", t("Falta la clave de TMDb: {n} títulos de carpetas manuales esperan", n=r["quedan"]), None
    if r["estado"] == "en_marcha":
        return "skipped", t("Ya hay una identificación de carpetas manuales en marcha"), None
    if r["estado"] == "nada":
        return "completed", t("No hay nada por identificar en las carpetas manuales"), None
    resumen = t("{identificadas} identificados por su id, {propuestas} con propuesta de TMDb; quedan {quedan} por "
                "buscar", identificadas=r["identificadas"], propuestas=r["propuestas"], quedan=r["quedan"])
    if r.get("sugeridas_ia", 0) or r.get("quedan_ia", 0) or r.get("error_ia"):
        resumen += " " + t("Sugerencias de IA: {n}; quedan {quedan} por preguntar.", n=r.get("sugeridas_ia", 0),
                           quedan=r.get("quedan_ia", 0))
    if r.get("error_ia"):
        resumen += " " + t("(la IA ha fallado: {motivo})", motivo=r.get("error_ia"))
    # Titles left for the AI assistant go on in a minute too, unless it is failing: then the usual interval.
    quedan = r["quedan"] + (0 if r.get("error_ia") else r.get("quedan_ia", 0))
    if r["error"]:
        resumen += " " + t("(se paró: {motivo})", motivo=r["error"])
        hizo_algo = r["identificadas"] or r["propuestas"] or r.get("sugeridas_ia", 0)
        # TMDb failing: the next pass waits for the usual interval, even after some progress. A sync that started:
        # the next tick, right after it.
        return ("completed" if hizo_algo else "failed"), resumen, (
            0.0 if r["parada"] == "sincronizacion" and quedan > 0 else None)
    return "completed", resumen, (0.0 if quedan > 0 else None)


def _clave_pedida(task_key: str) -> str:
    return f"tarea_pedida:{task_key}"


def _run_intake(conn: sqlite3.Connection) -> tuple[str, str, Optional[float]]:
    # No task_runs row, like vigilar-instancias: every 5 minutes it would fill «Últimas tareas ejecutadas» (SIN_HISTORIAL).
    from .intake_folder import watch_intake_folders
    return watch_intake_folders(conn)


def pedir_pronto(conn: sqlite3.Connection, task_key: str) -> None:
    """Brings an enabled task forward to the next tick (within a minute), unless it is due sooner already. Asked while
    it runs, it runs again right after: the request is kept apart (app_state) so the end of that run can't lose it."""
    from ..database import set_state
    ahora = _now_iso()
    set_state(conn, _clave_pedida(task_key), ahora)
    conn.execute("UPDATE scheduled_tasks SET next_run_at = ? WHERE task_key = ? AND enabled = 1 "
                 "AND (next_run_at IS NULL OR next_run_at > ?)", (ahora, task_key, ahora))
    conn.commit()


def _run_emu_cuenta(conn: sqlite3.Connection) -> tuple[str, str]:
    # Sin fila en task_runs, como vigilar-instancias: cada hora llenaría «Últimas tareas ejecutadas».
    # eMuwarez y luego cada otro tracker con clave: el fallo de uno no para a los demás.
    from .emu_profile import profiles
    perfil = profiles(conn)
    todos = [p for p in (perfil, *perfil["otros"]) if p["configured"]]
    if not todos:
        return "skipped", t("Sin ninguna API key de tracker en Configuración")
    textos = [p["error"] or f"Ratio {p['ratio']} · bonus {p['seedbonus']}" for p in todos]
    if len(todos) > 1:
        textos = [f"{p['nombre']}: {texto}" for p, texto in zip(todos, textos)]
    return ("failed" if any(p["error"] for p in todos) else "completed"), " · ".join(textos)


def _run_emu_mis_subidas(conn: sqlite3.Connection) -> tuple[str, str]:
    from .my_torrents import sync
    return _con_registro(conn, TASK_EMU_MIS_SUBIDAS, lambda: sync(conn))


def _run_screenshots(conn: sqlite3.Connection) -> tuple[str, str]:
    from .screenshot_health import run_task
    return _con_registro(conn, TASK_SCREENSHOTS, lambda: run_task(conn))


def _run_seeding(conn: sqlite3.Connection) -> tuple[str, str]:
    from .seeding_watch import run_task
    return run_task(conn)


# Clave donde se recuerda de qué versión ya se avisó, para no repetir el aviso
# cada hora mientras no actualices.
_ESTADO_ULTIMO_AVISO = "version_avisada_commit"


def _run_check_version(conn: sqlite3.Connection) -> tuple[str, str]:
    """Comprueba si hay una imagen más nueva publicada.

    Deja constancia en `task_runs`, que es lo que alimenta "Últimas tareas
    ejecutadas" del Panel: `run_scheduled_task` solo actualiza la fila de la
    tarea programada, así que cada tarea registra su propia ejecución (igual
    que hace la sincronización de biblioteca).

    Avisa UNA sola vez por versión: mientras no actualices, la tarea sigue
    corriendo cada hora y diciendo que hay novedad en su resumen, pero la
    notificación no se repite. Se vuelve a avisar cuando el manifiesto publica
    un commit distinto del ya avisado."""
    from .tasks import finish_task, start_task

    run_id = start_task(conn, TASK_CHECK_VERSION, t("Comprobando versión…"))
    try:
        estado, resumen = _comprobar_version(conn)
    except Exception as exc:
        finish_task(conn, run_id, "failed", texto_de_error(exc))
        raise
    finish_task(conn, run_id, estado, resumen)
    return estado, resumen


def _comprobar_version(conn: sqlite3.Connection) -> tuple[str, str]:
    from ..database import get_state, set_state
    from .version_info import estado_de_version

    r = estado_de_version(forzar=True)

    if r["estado"] == "desconocido":
        # No es un fallo de la tarea: es que no se pudo comparar (sin
        # manifiesto, sin sellar, o la red). Se registra tal cual.
        return "skipped", r.get("motivo") or t("No se pudo comprobar la versión.")

    if r["estado"] == "al_dia":
        return "completed", t("Al día ({version})", version=r.get("commit_corto") or r["version"])

    ultimo = (r.get("ultima") or {}).get("commit")
    ya_avisado = get_state(conn, _ESTADO_ULTIMO_AVISO)
    if ya_avisado == ultimo:
        return "completed", t("Hay una versión más nueva (ya avisado)")

    from .notification_center import emit
    version = (r.get("ultima") or {}).get("version") or r.get("version")
    emit(
        conn, "version_available",
        t("Hay una versión más nueva: v{version}", version=version),
        level="warning",
    )
    set_state(conn, _ESTADO_ULTIMO_AVISO, ultimo or "")
    conn.commit()
    return "completed", t("Hay una versión más nueva: avisado")


def _con_registro(conn: sqlite3.Connection, task_key: str, trabajo: Callable[[], tuple[str, str]]) -> tuple[str, str]:
    """Deja constancia en `task_runs` (lo que enseña «Ver logs»), como la comprobación de versión. Un `busy` (una subida en
    marcha: se reintenta cada minuto) no se apunta."""
    from .tasks import discard_task, finish_task, start_task

    run_id = start_task(conn, task_key, t("En marcha…"))
    try:
        estado, resumen = trabajo()
    except Exception as exc:
        finish_task(conn, run_id, "failed", texto_de_error(exc))
        raise
    if estado == "busy":
        discard_task(conn, run_id)
    else:
        # The history and its UI know "skipped": a run that found another one going is shown as that.
        finish_task(conn, run_id, "skipped" if estado == ALREADY_RUNNING else estado, resumen)
    return estado, resumen


# Lo que enseña «Ver logs» de cada tarea son sus filas de `task_runs`, con su task_key como nombre, salvo:
# - la descarga completa del catálogo, que apunta cada lectura del catálogo (completa o de lo nuevo) como «sync-emu-catalog»;
# - las que corren tan a menudo que llenarían «Últimas tareas ejecutadas»: de ellas, la última ejecución, la de la tarea.
NOMBRE_EN_TASK_RUNS = {TASK_EMU_CATALOG_FULL: "sync-emu-catalog", TASK_EMU_CATALOG_NEW: "sync-emu-catalog"}
SIN_HISTORIAL = frozenset({TASK_INSTANCE_WATCH, TASK_EMU_CUENTA, TASK_CARPETAS, TASK_INTAKE, TASK_SEEDING})
# Tasks whose last run found the app busy (an upload running): their retries every minute log at DEBUG.
_BUSY_LAST_TIME: set[str] = set()


def historial_de_tarea(conn: sqlite3.Connection, task_key: str, limit: int = 20) -> dict:
    """{"logs": [...], "sin_historial": bool} para «Ver logs». ValueError si la tarea no existe."""
    from .tasks import list_tasks_by_name

    task = get_scheduled_task(conn, task_key)
    if not task:
        raise UnknownTask(task_key)
    if task_key not in SIN_HISTORIAL:
        return {"logs": list_tasks_by_name(conn, NOMBRE_EN_TASK_RUNS.get(task_key, task_key), limit=limit),
                "sin_historial": False}
    ultima = [] if not task.get("last_run_at") else [{
        "id": 0, "name": task_key, "status": task.get("last_status") or "completed", "started_at": task["last_run_at"],
        "finished_at": task["last_run_at"], "summary": task.get("last_summary"), "details": None,
    }]
    return {"logs": ultima, "sin_historial": True}


def _run_backup(conn: sqlite3.Connection) -> tuple[str, str]:
    from .backup_service import crear_copia_automatica
    from .maintenance_service import valor_opcion

    def trabajo() -> tuple[str, str]:
        r = crear_copia_automatica(
            conservar=valor_opcion(conn, "copias.conservar"),
            incluir_claves=bool(valor_opcion(conn, "copias.incluir_claves")),
        )
        if not r["ok"]:
            return "failed", r["error"]
        resumen = t("Copia {name} ({size})", name=r["archive_name"], size=_tamano_legible(r["size_bytes"]))
        if r["include_secrets"]:
            resumen += t(" con claves")
        if r["retiradas"]:
            n = len(r["retiradas"])
            resumen += t("; 1 automática antigua retirada") if n == 1 else t("; {n} automáticas antiguas retiradas", n=n)
        return "completed", resumen

    try:
        estado, resumen = _con_registro(conn, TASK_BACKUP, trabajo)
    except Exception as exc:
        _avisar_copia_fallida(conn, texto_de_error(exc))
        raise
    if estado == "failed":
        _avisar_copia_fallida(conn, resumen)
    return estado, resumen


def _avisar_copia_fallida(conn: sqlite3.Connection, motivo: str) -> None:
    from .notification_center import emit
    # Fuera de EVENT_TYPES a propósito: la campana la guarda aunque el usuario haya cerrado su lista de eventos.
    emit(conn, "backup_failed", t("La copia de seguridad programada ha fallado"), motivo, level="error")


def _run_resumen_peticiones(conn: sqlite3.Connection) -> tuple[str, str]:
    from .request_digest import enviar_resumen
    return _con_registro(conn, TASK_RESUMEN_PETICIONES, lambda: enviar_resumen(conn))


def _run_maintenance(conn: sqlite3.Connection) -> tuple[str, str]:
    from .maintenance_service import ejecutar_mantenimiento

    return _con_registro(conn, TASK_MAINTENANCE, lambda: ejecutar_mantenimiento(conn))


def _sin_instancias(conn: sqlite3.Connection) -> Optional[str]:
    """No instance to sync and no library left. With items still stored (every instance turned off) the run goes on:
    its recompute pass refreshes what depends on settings (e.g. «ignorar especiales») that no other event refreshes."""
    from .instances import list_instances
    if list_instances(conn, enabled_only=True) or conn.execute("SELECT 1 FROM library_items LIMIT 1").fetchone():
        return None
    return t("No hay instancias activas que sincronizar")


def _sin_claves(conn: sqlite3.Connection) -> Optional[str]:
    """No tracker has its API key set in Configuración (the old CLI config's key is read by the request sync only):
    nothing to read from any."""
    from .trackers import TRACKERS, tiene_clave
    if any(tiene_clave(conn, tr) for tr in TRACKERS.values()):
        return None
    return t("Sin ninguna API key de tracker en Configuración")


def _sin_peticiones_que_leer(conn: sqlite3.Connection) -> Optional[str]:
    from .requests import reason_nothing_to_read
    return reason_nothing_to_read(conn)


def _sin_carpetas_de_entrada(conn: sqlite3.Connection) -> Optional[str]:
    from .intake_folder import nothing_to_watch
    return nothing_to_watch(conn)


def _sin_instancias_que_vigilar(conn: sqlite3.Connection) -> Optional[str]:
    from .instance_watch import nothing_to_watch
    return nothing_to_watch(conn)


def _sin_seeding_que_vigilar(conn: sqlite3.Connection) -> Optional[str]:
    from .seeding_watch import nothing_to_watch
    return nothing_to_watch(conn)


def _nada_que_identificar(conn: sqlite3.Connection) -> Optional[str]:
    from .library.carpeta import nada_que_identificar
    return t("No hay nada por identificar en las carpetas manuales") if nada_que_identificar(conn) else None


def _nada_que_resumir(conn: sqlite3.Connection) -> Optional[str]:
    from .request_digest import nothing_to_send
    return nothing_to_send(conn)


# The tasks that can have nothing to do, each with a cheap check (database reads only, never the network) that answers
# why, or None when there is work. `run_scheduled_task` asks it first: with a reason the task is not run at all (no
# «started» event, no task_runs row, no tracker call) and its last result says why, as «Omitido». The check is repeated
# on every turn of the task, so one that gets work (a folder marked as intake, a key set) runs on its next turn.
_SIN_TRABAJO: dict[str, Callable[[sqlite3.Connection], Optional[str]]] = {
    TASK_LIBRARY_SYNC: _sin_instancias,
    TASK_EMU_SYNC: _sin_peticiones_que_leer,
    TASK_EMU_CATALOG_FULL: _sin_claves,
    TASK_EMU_CATALOG_NEW: _sin_claves,
    TASK_CARPETAS: _nada_que_identificar,
    TASK_INTAKE: _sin_carpetas_de_entrada,
    TASK_INSTANCE_WATCH: _sin_instancias_que_vigilar,
    TASK_EMU_CUENTA: _sin_claves,
    TASK_EMU_MIS_SUBIDAS: _sin_claves,
    TASK_SEEDING: _sin_seeding_que_vigilar,
    TASK_RESUMEN_PETICIONES: _nada_que_resumir,
}


def _motivo_sin_trabajo(conn: sqlite3.Connection, task_key: str) -> Optional[str]:
    """Why the task has nothing to do now, or None to run it. A check that fails never stops the task from running."""
    comprobar = _SIN_TRABAJO.get(task_key)
    if comprobar is None:
        return None
    try:
        return comprobar(conn)
    except Exception:  # noqa: BLE001 - the task's own run reports whatever is wrong
        logger.exception("No se pudo comprobar si la tarea «%s» tiene algo que hacer", task_key)
        return None


_EXECUTORS = {
    TASK_LIBRARY_SYNC: _run_library_sync,
    TASK_EMU_SYNC: _run_emu_sync,
    TASK_EMU_CATALOG_FULL: _run_emu_catalog_full,
    TASK_EMU_CATALOG_NEW: _run_emu_catalog_new,
    TASK_INSTANCE_WATCH: _run_instance_watch,
    TASK_CARPETAS: _run_identificar_carpetas,
    TASK_INTAKE: _run_intake,
    TASK_EMU_CUENTA: _run_emu_cuenta,
    TASK_EMU_MIS_SUBIDAS: _run_emu_mis_subidas,
    TASK_SCREENSHOTS: _run_screenshots,
    TASK_SEEDING: _run_seeding,
    TASK_CHECK_VERSION: _run_check_version,
    TASK_BACKUP: _run_backup,
    TASK_MAINTENANCE: _run_maintenance,
    TASK_RESUMEN_PETICIONES: _run_resumen_peticiones,
}


# The tasks running now in this process (the scheduler and every manual run share it: one server process), as a count
# per key: a second call of a task already running (which its own guard skips) must not clear the first one's mark when
# it returns. Kept in memory, not in task_runs, so a run cut short by a restart never leaves a task marked as running.
_RUNNING: dict[str, int] = {}
_RUNNING_LOCK = threading.Lock()
# The last «Ejecutar ahora» of each task: some take minutes, so they go on after the request that started them.
_MANUAL_RUNS = BackgroundRuns("tarea")


def running_task_keys() -> frozenset[str]:
    """The task_keys whose run started in this process and hasn't finished yet.

    The catalog tasks only launch the catalog walk in a thread and return, so the one of that walk's mode counts as
    running for as long as it does (the same progress the library's sync card reads)."""
    with _RUNNING_LOCK:
        keys = {key for key, count in _RUNNING.items() if count > 0}
    keys |= _MANUAL_RUNS.running()
    from .emu_catalog import get_sync_progress
    progreso = get_sync_progress()
    if progreso.get("active"):
        keys.add(TASK_EMU_CATALOG_FULL if progreso.get("mode") == "full" else TASK_EMU_CATALOG_NEW)
    return frozenset(keys)


def last_manual_run(task_key: str) -> Optional[dict]:
    """The last run `start_scheduled_task` launched: its `result` is what run_scheduled_task answers."""
    return _MANUAL_RUNS.last(task_key)


def _runnable_task(conn: sqlite3.Connection, task_key: str, *, manual: bool) -> dict:
    task = get_scheduled_task(conn, task_key)
    if not task:
        raise UnknownTask(task_key)
    if manual and not task["manual_allowed"]:
        raise ValueError(t("Esta tarea no admite ejecución manual, para no saturar el servicio."))
    if task_key not in _EXECUTORS:
        raise ValueError(t("Sin ejecutor registrado para: {task}", task=task_key))
    return task


def start_scheduled_task(conn: sqlite3.Connection, task_key: str) -> dict:
    """«Ejecutar ahora» in the background: its run, to follow with last_manual_run. Same ValueErrors as
    run_scheduled_task, and AlreadyRunning while a run of the task is going."""
    _runnable_task(conn, task_key, manual=True)
    with _RUNNING_LOCK:
        if _RUNNING.get(task_key, 0) > 0:
            raise AlreadyRunning()

    def _work(finish: Finish) -> None:
        from ..database import db
        try:
            with db() as own:
                run_scheduled_task(own, task_key, manual=True, finish=finish)
        except Exception as exc:  # noqa: BLE001 - it ended without its own event: Tareas must stop showing it busy
            logger.exception("Tarea programada «%s» lanzada a mano: no se completó", task_key)
            finish(error=texto_de_error(exc))
            publish(EVENT_TASK_SKIPPED, {"task_key": task_key})

    return _MANUAL_RUNS.start(task_key, _work)


def run_scheduled_task(conn: sqlite3.Connection, task_key: str, *, manual: bool = False,
                       finish: Optional[Finish] = None) -> dict:
    """Execute one scheduled task. Never raises past this point for
    known failures — they're recorded as status='failed' and returned,
    not thrown, so a scheduler tick or a manual-run API call always gets
    a clean result. Raises ValueError only for programmer errors (unknown
    task_key, or a manual run attempted against a manual_allowed=0 task).
    `finish` (start_scheduled_task's) gets the result right before the event that says the run ended."""
    task = _runnable_task(conn, task_key, manual=manual)
    executor = _EXECUTORS[task_key]

    from ..database import delete_state
    # A request made before this run is served by it; one made while it runs is seen at the end.
    delete_state(conn, _clave_pedida(task_key))
    conn.commit()   # even with nothing deleted: the DELETE opened a write transaction the executor must not wait on
    empezada = monotonic_clock.monotonic()
    retry_after: Optional[float] = None
    sin_trabajo = _motivo_sin_trabajo(conn, task_key)
    if sin_trabajo is not None:
        # Nothing to do: not run, not announced as running, and its turn is logged at DEBUG.
        status, summary = "skipped", sin_trabajo
        logger.debug("Tarea programada «%s» sin nada que hacer: %s", task_key, sin_trabajo)
    else:
        with _RUNNING_LOCK:
            _RUNNING[task_key] = _RUNNING.get(task_key, 0) + 1
        publish(EVENT_TASK_STARTED, {"task_key": task_key})
        # Frequent tasks, and the start of a task retried each minute while the app is busy, log at DEBUG unless they fail.
        nivel = logging.DEBUG if task_key in SIN_HISTORIAL or task_key in _BUSY_LAST_TIME else None
        log_event(logger, "task", "start", "Tarea programada", level=nivel, task=task_key, manual=manual)
        try:
            status, summary, *rest = executor(conn)
            if rest and rest[0] is not None:
                retry_after = float(rest[0])
        except Exception as exc:
            status, summary = "failed", texto_de_error(exc)
        finally:
            with _RUNNING_LOCK:
                _RUNNING[task_key] -= 1
                if _RUNNING[task_key] <= 0:
                    del _RUNNING[task_key]

    if status == "busy":
        _BUSY_LAST_TIME.add(task_key)
    else:
        _BUSY_LAST_TIME.discard(task_key)
    try:
        task = get_scheduled_task(conn, task_key) or task  # el horario pudo cambiar mientras corría
        if status == "busy":
            # Una subida en marcha: se reintenta en el siguiente tick, sin tocar la última ejecución ni avisar cada minuto.
            next_run_at = _now().isoformat()
            conn.execute("UPDATE scheduled_tasks SET next_run_at = ? WHERE task_key = ?", (next_run_at, task_key))
            conn.commit()
        elif status == ALREADY_RUNNING:
            # Another run of it is still going: that one writes the result and the next run, so its claim (and the
            # schedule a restart would read) stays as it is.
            next_run_at = task.get("next_run_at")
        else:
            next_run = _proxima_ejecucion(task, _now())
            if retry_after is not None:
                # A throttled run tries again a minute after the throttle lifts, if that comes before its next turn.
                next_run = min(next_run, _now() + timedelta(seconds=max(0.0, retry_after) + 60))
            next_run_at = next_run.isoformat()
            conn.execute(
                """UPDATE scheduled_tasks
                   SET last_run_at = ?, last_status = ?, last_summary = ?, next_run_at = ?, updated_at = CURRENT_TIMESTAMP
                   WHERE task_key = ?""",
                (_now_iso(), status, summary, next_run_at, task_key),
            )
            # pedir_pronto while it ran (a scan with new titles) wins over the usual interval. Read after writing the schedule:
            # a request after this line sets its own next run, one before it is still here.
            if delete_state(conn, _clave_pedida(task_key)) and task["enabled"]:
                next_run_at = _now_iso()
                conn.execute("UPDATE scheduled_tasks SET next_run_at = ? WHERE task_key = ?", (next_run_at, task_key))
            conn.commit()
    except Exception as exc:
        log_event(logger, "task", "fail", "Tarea programada: no se pudo guardar el resultado", task=task_key,
                  manual=manual, status=status, durationMs=duration_ms(empezada), error=texto_de_error(exc))
        raise
    if status == "failed":
        # The account task's summary also carries the healthy trackers' ratio and bonus: the log only says it failed.
        log_event(logger, "task", "fail", "Tarea programada", task=task_key, manual=manual,
                  durationMs=duration_ms(empezada), error=None if task_key == TASK_EMU_CUENTA else summary)
    else:
        log_event(logger, "task", "end", "Tarea programada",
                  level=logging.DEBUG if status in ("busy", ALREADY_RUNNING) or task_key in SIN_HISTORIAL
                  or sin_trabajo is not None else None,
                  task=task_key, manual=manual, status=status, durationMs=duration_ms(empezada))
    stepped_aside = status in ("busy", ALREADY_RUNNING)
    result = {"task_key": task_key, "status": "skipped" if stepped_aside else status, "summary": summary,
              "next_run_at": next_run_at}
    if finish is not None:
        finish(result=result)
    if stepped_aside:
        publish(EVENT_TASK_SKIPPED, {"task_key": task_key})
        return result
    if sin_trabajo is not None:
        # Nothing ran: Tareas shows the reason and the next turn, but the Panel and Instancias, which reload on
        # `tarea-terminada`, have nothing new to read (with nothing to watch, every five minutes).
        publish(EVENT_TASK_SKIPPED, {"task_key": task_key})
        return result
    # "Últimas tareas ejecutadas" sondeaba cada 30 segundos. Aquí termina toda
    # tarea, la lance el reloj o el botón de Ejecutar ahora.
    publish(EVENT_TASK, {"task_key": task_key, "status": status})
    return result


def claim_due_tasks(conn: sqlite3.Connection) -> list[str]:
    """Return the task_keys that are due right now, and immediately push
    their next_run_at forward by a short grace window so a concurrent tick
    can't pick the same task up again while it's still running. The real
    next_run_at is set by run_scheduled_task() once the run finishes.

    Single-process scheduler (one asyncio loop per `web serve` process) —
    no cross-process race to worry about, only same-process re-entrancy,
    which this claim step prevents."""
    ensure_default_tasks(conn)
    now_iso = _now_iso()
    rows = conn.execute(
        "SELECT task_key FROM scheduled_tasks WHERE enabled = 1 AND (next_run_at IS NULL OR next_run_at <= ?)",
        (now_iso,),
    ).fetchall()
    claimed = [row["task_key"] for row in rows]
    if claimed:
        grace_until = (_now() + timedelta(minutes=5)).isoformat()
        conn.executemany(
            "UPDATE scheduled_tasks SET next_run_at = ? WHERE task_key = ?",
            [(grace_until, task_key) for task_key in claimed],
        )
        conn.commit()
    return claimed


def tick_due_tasks() -> list[dict]:
    """Open its own connection, claim + run whatever is due, close.
    Designed to be called from a worker thread (e.g. via
    `asyncio.to_thread(tick_due_tasks)`), never on the event loop thread —
    the sync functions it calls use blocking HTTP (httpx) and sqlite3 I/O."""
    from ..database import connect, db_path, init_db

    conn = connect(db_path())
    init_db(conn)
    results = []
    try:
        # The screenshot scan waits on outside image hosts for up to its time budget: it goes last, so it never
        # holds back a backup or maintenance due in the same tick.
        for task_key in sorted(claim_due_tasks(conn), key=lambda key: key == TASK_SCREENSHOTS):
            try:
                results.append(run_scheduled_task(conn, task_key, manual=False))
            except Exception as exc:
                results.append({"task_key": task_key, "status": "failed", "summary": texto_de_error(exc), "next_run_at": None})
    finally:
        conn.close()
    return results


__all__ = [
    "TASK_LIBRARY_SYNC", "TASK_EMU_SYNC", "TASK_EMU_CATALOG_FULL", "TASK_EMU_CATALOG_NEW", "TASK_INSTANCE_WATCH", "TASK_EMU_CUENTA", "TASK_EMU_MIS_SUBIDAS", "TASK_CARPETAS", "TASK_INTAKE", "TASK_SCREENSHOTS", "TASK_SEEDING", "TASK_CHECK_VERSION", "TASK_BACKUP", "TASK_MAINTENANCE", "TASK_RESUMEN_PETICIONES", "DEFAULT_TASKS",
    "ensure_default_tasks", "list_scheduled_tasks", "get_scheduled_task",
    "set_task_interval", "set_task_schedule", "opciones_de_tarea", "set_task_options",
    "zona_horaria", "nombre_zona_horaria", "siguiente_a_hora_fija",
    "run_scheduled_task", "running_task_keys", "pedir_pronto", "claim_due_tasks", "tick_due_tasks",
]

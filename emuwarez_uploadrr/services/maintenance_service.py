"""SQLite maintenance."""
from __future__ import annotations

import logging
import os
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional

from .settings import get_setting_canonical, set_setting
from .source_engine.constants import ENGINE_VERSION
from .upload_states import ACTIVE_JOB_STATUSES
from .uploadrr_contract import get_runtime_settings
from ..i18n import N_, t
from ..integrations.base import error_inesperado, texto_de_error

logger = logging.getLogger(__name__)

VACUUM_CONFIRMATION = "MANTENIMIENTO_DB"


def _get_db_path() -> Path:
    env = os.environ.get("CONFIG_DIR")
    base = Path(env) if env else Path.home() / ".config" / "emuwarez-renamer"
    return base / "emuwarez_uploadrr.db"


def _size_on_disk(db: Path) -> int:
    """The .db plus its -wal: committed changes may still live in the WAL."""
    wal = db.with_name(db.name + "-wal")
    return db.stat().st_size + (wal.stat().st_size if wal.exists() else 0)


def get_database_maintenance_status() -> dict:
    """Returns DB size, page count and freelist (read-only)."""
    db = _get_db_path()
    if not db.exists():
        return {"ok": False, "error": t("BD no encontrada: {db}", db=db)}
    try:
        conn = sqlite3.connect(str(db))
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        page_count = conn.execute("PRAGMA page_count").fetchone()[0]
        freelist = conn.execute("PRAGMA freelist_count").fetchone()[0]
        conn.close()
        size_bytes = _size_on_disk(db)
        return {
            "ok": True,
            "db_path": str(db),
            "size_bytes": size_bytes,
            "page_size": page_size,
            "page_count": page_count,
            "freelist_count": freelist,
            "fragmentation_pct": round(freelist / page_count * 100, 1) if page_count else 0,
        }
    except Exception as exc:
        return {"ok": False, "error": error_inesperado(exc, N_("No se pudo leer el estado de la base"))}


def run_database_integrity_check() -> dict:
    """Runs PRAGMA integrity_check — read-only, no confirmation needed."""
    db = _get_db_path()
    if not db.exists():
        return {"ok": False, "error": t("BD no encontrada: {db}", db=db)}
    try:
        conn = sqlite3.connect(str(db))
        rows = conn.execute("PRAGMA integrity_check").fetchall()
        conn.close()
        results = [r[0] for r in rows]
        passed = results == ["ok"]
        return {
            "ok": passed,
            "db_path": str(db),
            "result": results,
            "message": t("Integridad OK") if passed else t("Problemas encontrados: {results}", results=results),
        }
    except Exception as exc:
        return {"ok": False, "error": error_inesperado(exc, N_("No se pudo comprobar la integridad de la base"))}


def run_database_vacuum(
    *,
    dry_run: bool = True,
    apply: bool = False,
    confirmation: str | None = None,
) -> dict:
    """Runs VACUUM on the database to reclaim space.

    dry_run=True previews. apply=True requires confirmation=MANTENIMIENTO_DB.
    """
    do_apply = apply and not dry_run
    if do_apply and confirmation != VACUUM_CONFIRMATION:
        return {
            "ok": False,
            "dry_run": dry_run,
            "error": t("Confirmación requerida: pasa confirmation='{confirmation}'", confirmation=VACUUM_CONFIRMATION),
        }

    db = _get_db_path()
    if not db.exists():
        return {"ok": False, "dry_run": dry_run, "error": t("BD no encontrada: {db}", db=db)}

    before = _size_on_disk(db)

    if dry_run or not do_apply:
        status = get_database_maintenance_status()
        freelist_count = status.get("freelist_count", 0)
        page_size = status.get("page_size", 0)
        estimated_bytes_freeable = freelist_count * page_size
        return {
            "ok": True,
            "dry_run": True,
            "action": "preview",
            "db_path": str(db),
            "size_bytes_before": before,
            "freelist_count": freelist_count,
            "page_size": page_size,
            "estimated_bytes_freeable": estimated_bytes_freeable,
            "message": t("Previsualización — ~{bytes} bytes liberables ({pages} páginas libres). VACUUM no ejecutado.",
                         bytes=f"{estimated_bytes_freeable:,}", pages=f"{freelist_count:,}"),
        }

    try:
        conn = sqlite3.connect(str(db))
        conn.execute("VACUUM")
        # WAL: sin esto el fichero no encoge mientras el servidor tenga conexiones abiertas
        busy = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
        conn.close()
    except Exception as exc:
        return {"ok": False, "dry_run": False, "error": error_inesperado(exc, N_("No se pudo compactar la base"))}

    after = _size_on_disk(db)
    saved = before - after
    return {
        "ok": True,
        "dry_run": False,
        "action": "vacuum",
        "db_path": str(db),
        "size_bytes_before": before,
        "size_bytes_after": after,
        "bytes_saved": saved,
        "message": (
            t("VACUUM completado, pero una lectura en curso no ha dejado liberar el espacio. Vuelve a ejecutarlo en un "
              "momento")
            if busy else t("VACUUM completado. Liberados {bytes} bytes", bytes=f"{saved:,}")
        ),
    }


# --- Mantenimiento nocturno: limpiar lo antiguo y optimizar la base -----------------------------------------
# Nunca toca upload_jobs ni nada que una subida enlace: historial, registros, avisos y lo que ya no se puede leer.

_DIAS_PROPUESTAS = 90
_DIAS_SESIONES = 90  # una sesión no vive más (auth_service.SESSION_MAX_DAYS): pasado eso solo queda el rastro

# clave de ajuste -> (etiqueta, por defecto, mínimo, máximo, nota). Con rango 0-1 es un interruptor.
OPCIONES: dict[str, tuple[str, int, int, int, str]] = {
    "mantenimiento.dias_tareas": (N_("Historial de tareas: conservar (días)"), 90, 7, 3650, ""),
    "mantenimiento.dias_registros": (N_("Registro de subidas terminadas: recortar pasados (días)"), 30, 1, 3650, ""),
    "mantenimiento.lineas_registro": (N_("Registro recortado: líneas que se dejan"), 200, 20, 100000, ""),
    "mantenimiento.dias_avisos": (N_("Avisos leídos: conservar (días)"), 30, 1, 3650, ""),
    "mantenimiento.dias_tmp": (
        N_("Capturas y temporales de cada subida: borrar pasados (días)"), 7, 1, 3650,
        N_("Reintentar o reenviar a qBittorrent una subida más antigua los vuelve a generar."),
    ),
    "copias.conservar": (N_("Copias automáticas que se guardan"), 7, 1, 365, ""),
    "copias.incluir_claves": (
        N_("Incluir las claves en las copias automáticas"), 0, 0, 1,
        N_("Quien pueda leer la carpeta de backups verá las claves (los archivos son solo legibles por su dueño)."),
    ),
}


def valor_opcion(conn: sqlite3.Connection, clave: str) -> int:
    _, defecto, minimo, maximo, _ = OPCIONES[clave]
    try:
        valor = int(get_setting_canonical(conn, clave, str(defecto)))
    except (TypeError, ValueError):
        return defecto
    return min(max(valor, minimo), maximo)


def leer_opciones(conn: sqlite3.Connection, claves: Iterable[str]) -> list[dict]:
    return [
        {"clave": c, "etiqueta": t(OPCIONES[c][0]), "valor": valor_opcion(conn, c), "minimo": OPCIONES[c][2],
         "maximo": OPCIONES[c][3], "nota": OPCIONES[c][4] and t(OPCIONES[c][4])}
        for c in claves
    ]


def guardar_opciones(conn: sqlite3.Connection, valores: dict[str, int]) -> None:
    """Todo o nada: si una opción no vale, no se guarda ninguna."""
    for clave, valor in valores.items():
        if clave not in OPCIONES:
            raise ValueError(t("Opción desconocida: {option}", option=clave))
        etiqueta, _, minimo, maximo, _ = OPCIONES[clave]
        if isinstance(valor, bool) or not isinstance(valor, int) or not minimo <= valor <= maximo:
            raise ValueError(t("{label}: tiene que estar entre {min} y {max}", label=t(etiqueta), min=minimo, max=maximo))
    for clave, valor in valores.items():
        set_setting(conn, clave, str(valor))
    conn.commit()


def _dia_de_corte(ahora: datetime, dias: int) -> str:
    # Las fechas se guardan en dos formatos (con espacio o con T): se compara solo el día.
    return (ahora - timedelta(days=dias)).strftime("%Y-%m-%d")


def podar_tareas(conn: sqlite3.Connection, dias: int, ahora: Optional[datetime] = None) -> int:
    """Borra las ejecuciones de tareas más viejas que `dias`. De cada tarea quedan siempre la última
    y la última completada (de ahí salen «última sincronización» y el diagnóstico)."""
    corte = _dia_de_corte(ahora or datetime.now(timezone.utc), dias)
    n = conn.execute(
        """DELETE FROM task_runs
           WHERE substr(started_at, 1, 10) < ?
             AND id NOT IN (SELECT MAX(id) FROM task_runs GROUP BY name)
             AND id NOT IN (SELECT MAX(id) FROM task_runs WHERE status = 'completed' GROUP BY name)""",
        (corte,),
    ).rowcount
    conn.commit()
    return n


def recortar_registros_de_subidas(
    conn: sqlite3.Connection, dias: int, lineas: int, ahora: Optional[datetime] = None,
) -> int:
    """De las subidas terminadas sin fallo (completadas o canceladas) y más viejas que `dias`, deja las
    últimas `lineas` del registro. Las fallidas conservan el registro entero; las vivas, también."""
    corte = _dia_de_corte(ahora or datetime.now(timezone.utc), dias)
    trabajos = [r[0] for r in conn.execute(
        """SELECT j.id FROM upload_jobs j
           WHERE j.status IN ('completed', 'cancelled') AND substr(j.updated_at, 1, 10) < ?
             AND (SELECT COUNT(*) FROM upload_job_logs l WHERE l.upload_job_id = j.id) > ?""",
        (corte, lineas),
    )]
    borradas = 0
    for job_id in trabajos:
        borradas += conn.execute(
            """DELETE FROM upload_job_logs WHERE upload_job_id = ? AND id NOT IN (
                   SELECT id FROM upload_job_logs WHERE upload_job_id = ?
                   ORDER BY sequence DESC, id DESC LIMIT ?)""",
            (job_id, job_id, lineas),
        ).rowcount
        conn.commit()  # una transacción corta por subida: las que están escribiendo su registro no esperan
    return borradas


def podar_avisos_leidos(conn: sqlite3.Connection, dias: int, ahora: Optional[datetime] = None) -> int:
    """Borra los avisos ya leídos más viejos que `dias`; los sin leer no se tocan."""
    corte = _dia_de_corte(ahora or datetime.now(timezone.utc), dias)
    n = conn.execute(
        "DELETE FROM notifications WHERE read_at IS NOT NULL AND substr(created_at, 1, 10) < ?", (corte,),
    ).rowcount
    conn.commit()
    return n


def podar_tmp_de_uploadrr(conn: sqlite3.Connection, dias: int, ahora: Optional[datetime] = None) -> int:
    """Borra de la carpeta tmp de Uploadrr lo que dejó cada subida (capturas, BASE.torrent, descripción) cuando
    nada de ello se toca desde hace `dias` y no es de una subida en marcha. Nadie más lo borraba. Un reintento o un
    reenvío a qBittorrent posterior lo vuelve a generar. Solo carpetas reales dentro de tmp: un enlace no se sigue."""
    from .upload_execution.consultas import nombre_en_tmp
    carpeta = get_runtime_settings(conn)["uploadrr_path"]  # sin el ajuste, el Uploadrr de la imagen
    corte = (ahora or datetime.now(timezone.utc)).timestamp() - dias * 86400
    # Con el nombre que usa Uploadrr: el de un enlace simbólico es el del fichero de la biblioteca.
    en_marcha = {nombre_en_tmp(ruta) for fila in conn.execute(
        f"""SELECT path, prepared_path FROM upload_jobs
            WHERE status IN ({",".join("?" * len(ACTIVE_JOB_STATUSES))}) OR reenvio_qbit_estado = 'en_curso'""",
        tuple(ACTIVE_JOB_STATUSES)) for ruta in fila if ruta}
    try:
        entradas = list(os.scandir(Path(carpeta) / "tmp"))
    except OSError:
        return 0
    borradas = 0
    for entrada in entradas:
        # `.cerrojos` holds Uploadrr's per-name locks: deleting it under a running upload would let a second one in.
        if entrada.name in en_marcha or entrada.name == ".cerrojos" or not entrada.is_dir(follow_symlinks=False):
            continue
        try:
            ultimo = max([entrada.stat(follow_symlinks=False).st_mtime,
                          *(hijo.stat(follow_symlinks=False).st_mtime for hijo in os.scandir(entrada.path))])
            if ultimo < corte:
                shutil.rmtree(entrada.path)
                borradas += 1
        except OSError as exc:
            logger.warning("No se pudo borrar una carpeta temporal de Uploadrr: %s", type(exc).__name__)
    return borradas


def podar_remux_abandonados(conn: sqlite3.Connection, ahora: Optional[datetime] = None) -> int:
    """Borra los `.remux.mkv.part` que dejó un reordenado de pistas matado (docker restart, OOM) junto a un archivo que
    nadie volvió a reordenar: solo en las carpetas de los elementos y de las subidas, y pasado el timeout de mkvmerge."""
    from .mkv_remux import _RESTO_ABANDONADO_S, _SUFIJO_PARTE
    from .path_mapping import get_path_mappings, resolve_local_path
    mapeos = get_path_mappings(conn)
    carpetas = {os.path.dirname(resolve_local_path(ruta, mappings=mapeos)) for (ruta,) in conn.execute(
        "SELECT path FROM library_items WHERE path IS NOT NULL AND path != ''")}
    for (ruta,) in conn.execute("SELECT DISTINCT prepared_path FROM upload_jobs WHERE prepared_path IS NOT NULL"):
        carpetas.add(ruta if os.path.isdir(ruta) else os.path.dirname(ruta))
    limite = (ahora or datetime.now(timezone.utc)).timestamp() - _RESTO_ABANDONADO_S
    borrados = 0
    for carpeta in carpetas:
        try:
            entradas = list(os.scandir(carpeta))
        except OSError:
            continue
        for entrada in entradas:
            try:
                if (entrada.name.endswith(_SUFIJO_PARTE) and entrada.is_file(follow_symlinks=False)
                        and entrada.stat(follow_symlinks=False).st_mtime < limite):
                    os.remove(entrada.path)
                    borrados += 1
            except OSError as exc:
                logger.warning("No se pudo borrar un temporal de remux: %s", type(exc).__name__)
    return borrados


def podar_propuestas_caducadas(conn: sqlite3.Connection, ahora: Optional[datetime] = None) -> int:
    """Borra las propuestas de nombre que otra más nueva dejó caducadas hace más de _DIAS_PROPUESTAS, salvo las que
    una subida guarda como la suya: cada vez que se rehace una propuesta, la anterior se quedaba para siempre."""
    corte = _dia_de_corte(ahora or datetime.now(timezone.utc), _DIAS_PROPUESTAS)
    n = conn.execute(
        """DELETE FROM nomenclature_proposals
           WHERE status = 'expired' AND substr(updated_at, 1, 10) < ?
             AND id NOT IN (SELECT nomenclature_proposal_id FROM upload_jobs
                            WHERE nomenclature_proposal_id IS NOT NULL)""",
        (corte,),
    ).rowcount
    conn.commit()
    return n


def podar_restos(conn: sqlite3.Connection, ahora: Optional[datetime] = None) -> int:
    """Lo que ya no se puede volver a leer: la caché del motor de fuentes de otra versión del motor, las sesiones
    sin usar desde hace más de _DIAS_SESIONES (guardan IP y navegador) y la marca «lote avisado» de lotes sin subidas."""
    corte = _dia_de_corte(ahora or datetime.now(timezone.utc), _DIAS_SESIONES)
    n = conn.execute("DELETE FROM source_engine_cache WHERE engine_version != ?", (ENGINE_VERSION,)).rowcount
    n += conn.execute(
        "DELETE FROM auth_sessions WHERE substr(COALESCE(last_used_at, created_at), 1, 10) < ?", (corte,)).rowcount
    n += conn.execute(
        """DELETE FROM app_state WHERE key LIKE 'lote_avisado:%'
           AND substr(key, 14) NOT IN (SELECT lote_id FROM upload_jobs WHERE lote_id IS NOT NULL)""").rowcount
    conn.commit()
    return n


def optimizar_base(conn: sqlite3.Connection) -> bool:
    """PRAGMA optimize y vaciar el WAL. False si otro uso de la base no ha dejado hacerlo del todo: no es un fallo, lo
    acaba la próxima vez."""
    conn.commit()
    optimized = True
    try:
        # The write lock is taken first: `optimize` asks for it halfway, where SQLite refuses at once instead of waiting
        # the busy_timeout, so any short write of a request made it fail.
        conn.execute("BEGIN IMMEDIATE")
        # 0x10000: todas las tablas, no solo las que ha leído esta conexión (la del planificador no lee la biblioteca);
        # 0x10: con analysis_limit, para no tener el bloqueo mucho rato. Son de SQLite 3.46 (la imagen); antes se ignoran.
        conn.execute("PRAGMA optimize(0x10012)")
        conn.commit()
    except sqlite3.OperationalError as exc:
        conn.rollback()
        # The low byte is the primary code: SQLITE_BUSY_SNAPSHOT and the like count too.
        if (getattr(exc, "sqlite_errorcode", None) or 0) & 0xFF != sqlite3.SQLITE_BUSY:
            raise
        logger.info("Base ocupada al optimizarla: se deja para la próxima vez (%s)", exc)
        optimized = False
    return conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0 and optimized


def ejecutar_mantenimiento(conn: sqlite3.Connection, ahora: Optional[datetime] = None) -> tuple[str, str]:
    """La tarea nocturna. Cada paso es independiente: si uno falla, los demás se hacen igual y el resumen lo dice."""
    ahora = ahora or datetime.now(timezone.utc)
    dias_tareas, dias_registros, lineas, dias_avisos, dias_tmp = (valor_opcion(conn, c) for c in (
        "mantenimiento.dias_tareas", "mantenimiento.dias_registros",
        "mantenimiento.lineas_registro", "mantenimiento.dias_avisos", "mantenimiento.dias_tmp"))
    pasos = (
        (N_("ejecuciones de tareas"), lambda: podar_tareas(conn, dias_tareas, ahora)),
        (N_("líneas de registro de subidas"), lambda: recortar_registros_de_subidas(conn, dias_registros, lineas, ahora)),
        (N_("avisos leídos"), lambda: podar_avisos_leidos(conn, dias_avisos, ahora)),
        (N_("carpetas temporales de subidas"), lambda: podar_tmp_de_uploadrr(conn, dias_tmp, ahora)),
        (N_("propuestas de nombre caducadas"), lambda: podar_propuestas_caducadas(conn, ahora)),
        (N_("restos sin uso"), lambda: podar_restos(conn, ahora)),
        (N_("temporales de remux abandonados"), lambda: podar_remux_abandonados(conn, ahora)),
    )
    borrados: list[str] = []
    fallos: list[str] = []
    for nombre, paso in pasos:
        try:
            borrados.append(f"{paso()} {t(nombre)}")
        except sqlite3.Error as exc:
            conn.rollback()
            fallos.append(f"{t(nombre)}: {texto_de_error(exc)}")
    resumen = t("Borradas {list}", list=", ".join(borrados)) if borrados else t("No se ha borrado nada")
    try:
        if not optimizar_base(conn):
            resumen += t(". Base ocupada: se acabará de optimizar la próxima vez")
    except sqlite3.Error as exc:
        fallos.append(f"{t('optimizar')}: {texto_de_error(exc)}")
    if fallos:
        return "failed", t("{summary}. Fallos: {failures}", summary=resumen, failures="; ".join(fallos))
    return "completed", resumen

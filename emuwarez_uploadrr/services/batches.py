"""Lotes de subidas: varias subidas lanzadas de una vez (una tanda del asistente, y más adelante el modal «Subir por
lotes»). Un lote no es una tabla: es la etiqueta `upload_jobs.lote_id`, y lo que se sabe de él se deduce de sus filas.
Pertenece al lote la punta de cada cadena de reintentos que lleva esa etiqueta.

Todo el SQL de los lotes vive aquí o en upload_execution/consultas.py: web/ no habla SQL."""

from __future__ import annotations

import logging
import re
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Iterable

from .. import i18n
from . import trackers
from .upload_execution.consultas import CONDICION_PUNTA

# Copia vigilada en el frontend (frontend/src/utils/lote.ts, test_copias_frontend.py).
MAX_BATCH_ITEMS = 50
# Una tanda del asistente no tiene ese tope: son los capítulos o temporadas de una serie, elegidos uno a uno.
MAX_RUN_ITEMS = 2000
# 12 hexadecimales en minúscula: lo genera el servidor o, en las tandas del asistente, el navegador.
BATCH_ID_PATTERN = r"^[0-9a-f]{12}$"
_BATCH_ID = re.compile(BATCH_ID_PATTERN)
# Lo que se sube por lotes: una serie se elige por temporadas.
BATCH_KINDS = ("movie", "season", "episode")

logger = logging.getLogger("emuwarez.upload")


def new_batch_id() -> str:
    return secrets.token_hex(6)


def is_valid_batch_id(value: object) -> bool:
    return isinstance(value, str) and bool(_BATCH_ID.match(value))


def count_by_batch(conn: sqlite3.Connection, batch_ids: Iterable[str]) -> dict[str, int]:
    """Cuántos elementos (puntas de cadena) tiene cada lote, en una sola consulta. Solo BD local."""
    ids = sorted({i for i in batch_ids if i})
    if not ids:
        return {}
    rows = conn.execute(
        f"SELECT lote_id, COUNT(*) FROM upload_jobs WHERE lote_id IN ({','.join('?' * len(ids))}) "
        f"AND {CONDICION_PUNTA} GROUP BY lote_id",
        ids,
    ).fetchall()
    return {row[0]: row[1] for row in rows}


def _heads(conn: sqlite3.Connection, batch_id: str) -> list[dict]:
    """Los elementos del lote: la punta de cada cadena que lleva su etiqueta, en orden de id (el de la cola)."""
    from ..database import rows_to_dicts
    return rows_to_dicts(conn.execute(
        f"SELECT * FROM upload_jobs WHERE lote_id = ? AND {CONDICION_PUNTA} ORDER BY id", (batch_id,),
    ).fetchall())


def batch_summary(conn: sqlite3.Connection, batch_id: str) -> dict | None:
    """Cuántos elementos del lote hay en cada estado y qué se puede hacer con él. None si no hay ninguno.
    Solo BD local: nunca llama a eMuwarez ni a qBittorrent."""
    from .upload_states import ACTIVE_JOB_STATUSES, RETRYABLE_STATUSES
    heads = _heads(conn, batch_id)
    if not heads:
        return None
    states = [p.get("status") for p in heads]
    queued = states.count("queued")
    running = sum(1 for e in states if e in ACTIVE_JOB_STATUSES and e != "queued")
    retryable = sum(1 for e in states if e in RETRYABLE_STATUSES)
    stops = _stopped_by_brake(heads)
    return {
        "lote_id": batch_id,
        "total": len(heads),
        "en_cola": queued,
        "en_marcha": running,
        "completadas": states.count("completed"),
        "fallidas": states.count("failed"),
        "canceladas": states.count("cancelled"),
        "creado": min((p.get("created_at") or "") for p in heads) or None,
        "terminado": queued + running == 0,
        "puede_cancelar": queued + running > 0,
        "puede_reintentar": retryable > 0,
        # El freno (brake_if_systemic_failure): su motivo y cuántas puntas paró sin empezar. Cuentan en `canceladas`.
        "parado": stops[0].get("error_message") if stops else None,
        "paradas": len(stops),
    }


# ── El aviso de fin de lote (Ajustes → Notificaciones → «Una por lote») ──────────────────────────────────────────
#
# Con «Una por lote», las subidas de un lote no avisan una a una (_notify_upload_completed/_failed): cuando la última
# punta del lote llega a un estado final se emite una sola notificación `upload_batch_done` con el resumen. Un lote
# que se ha quedado en un elemento (se subió otra vez fuera de él) avisa como una suelta, igual que Subidas solo
# agrupa con más de uno.
#
# Que avise una sola vez: «¿soy el último?» y apuntar que ya se avisó van en la misma transacción BEGIN IMMEDIATE, y
# lo apuntado (app_state `lote_avisado:<lote_id>`) es la FIRMA del lote, los ids de sus puntas. Cada trabajo escribe
# su estado final antes de llamar aquí, así que el último en escribir siempre ve el lote entero terminado; si dos
# terminan a la vez y los dos lo ven, el segundo encuentra la firma ya apuntada y no avisa. «Reintentar fallidas»
# cambia las puntas (los reintentos son filas nuevas), así que cuando terminan los reintentos la firma es otra y el
# lote vuelve a avisar, con el resumen del lote entero. Reiniciar la aplicación no avisa: reconcile_interrupted_jobs
# marca los trabajos como fallidos sin pasar por aquí.

_BATCH_NOTIFIED_KEY = "lote_avisado:"
# Cuántos títulos de fallidas caben en el aviso; el resto se cuenta.
_MAX_FAILED_TITLES = 5


def notifies_per_batch(conn: sqlite3.Connection) -> bool:
    """Si Ajustes → Notificaciones dice «Una por lote»."""
    from .ajustes_registro import AVISO_LOTE_POR_LOTE
    from .settings import leer_ajuste
    return leer_ajuste(conn, "notify_lote_modo") == AVISO_LOTE_POR_LOTE


def notice_goes_in_batch(conn: sqlite3.Connection, job: dict | None) -> bool:
    """Si el aviso de fin de este trabajo lo sustituye el resumen de su lote: es de un lote de más de un elemento y
    el ajuste dice «Una por lote». Una subida suelta (sin lote) avisa siempre como siempre."""
    batch_id = (job or {}).get("lote_id")
    if not batch_id or not notifies_per_batch(conn):
        return False
    return count_by_batch(conn, [batch_id]).get(batch_id, 0) > 1


def _record_if_finished(conn: sqlite3.Connection, batch_id: str) -> list[dict] | None:
    """Las puntas del lote si acaba de terminar y nadie ha avisado de él con estas mismas puntas; apunta su firma en
    la misma transacción. None si no toca avisar."""
    from ..database import get_state, set_state
    from .upload_states import TERMINAL_STATUSES

    previous = conn.isolation_level
    conn.isolation_level = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            heads = _heads(conn, batch_id)
            signature = ",".join(str(p["id"]) for p in heads)
            key = _BATCH_NOTIFIED_KEY + batch_id
            if (len(heads) <= 1 or any(p.get("status") not in TERMINAL_STATUSES for p in heads)
                    or get_state(conn, key) == signature):
                conn.execute("ROLLBACK")
                return None
            set_state(conn, key, signature)
            conn.execute("COMMIT")
            return heads
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    finally:
        conn.isolation_level = previous


def _count(n: int, singular: str, plural: str) -> str:
    return i18n.t(singular if n == 1 else plural, n=n)


def _emit_summary(conn: sqlite3.Connection, batch_id: str, heads: list[dict]) -> None:
    from .notification_center import emit

    states = [p.get("status") for p in heads]
    completed, failed, cancelled = (states.count(e) for e in ("completed", "failed", "cancelled"))
    body = ", ".join((_count(len(heads), i18n.N_("{n} subida"), i18n.N_("{n} subidas")),
                      _count(completed, i18n.N_("{n} completada"), i18n.N_("{n} completadas")),
                      _count(failed, i18n.N_("{n} fallida"), i18n.N_("{n} fallidas")),
                      _count(cancelled, i18n.N_("{n} cancelada"), i18n.N_("{n} canceladas")))) + "."
    stops = _stopped_by_brake(heads)
    if stops:
        # El lote terminó porque lo paró el freno: lo dice el resumen, que con «Una por lote» es el único aviso.
        body += "\n" + _stop_sentence(stops[0].get("error_message") or "", len(stops))
    titles = [i18n.t("«{title}»", title=p.get("title") or i18n.t("Subida")) for p in heads if p.get("status") == "failed"]
    if titles:
        rest = len(titles) - _MAX_FAILED_TITLES
        body += "\n" + (i18n.t("Fallidas: {titles} y {n} más.", titles=", ".join(titles[:_MAX_FAILED_TITLES]), n=rest)
                       if rest > 0 else i18n.t("Fallidas: {titles}.", titles=", ".join(titles)))
    body += "\n" + i18n.t("Lote {batch_id}.", batch_id=batch_id)
    if completed == len(heads):
        level = "success"
    elif failed and not completed:
        level = "error"
    elif failed or (cancelled and completed):
        level = "warning"
    else:
        level = "info"
    # La campana abre Subidas filtrada por el lote: el lote_id (12 hexadecimales) cabe entero en entity_id, que es un
    # entero (48 bits, por debajo de los 53 que un número de JavaScript guarda sin perder nada).
    emit(conn, "upload_batch_done", i18n.t("Lote terminado"), body, level=level,
         entity_type="upload_lote", entity_id=int(batch_id, 16))


def notify_if_batch_finished(batch_id: str | None) -> bool:
    """Con «Una por lote», si el lote acaba de terminar (ninguna punta en cola, preparándose ni subiendo), emite su
    único aviso. Lo llama quien acaba de dejar una punta del lote en un estado final (terminar, fallar, cancelar),
    DESPUÉS de escribirlo. Se puede llamar de más: solo avisa una vez por juego de puntas. Nunca lanza.
    True si ha avisado."""
    if not is_valid_batch_id(batch_id):
        return False
    try:
        from ..database import connect
        conn = connect()
        try:
            if not notifies_per_batch(conn):
                return False
            heads = _record_if_finished(conn, batch_id)
            if heads is None:
                return False
            _emit_summary(conn, batch_id, heads)
            return True
        finally:
            conn.close()
    except Exception:
        logging.getLogger("emuwarez.notifications").exception("No se pudo emitir el aviso del lote %s", batch_id)
        return False


def notify_if_its_batch_finishes(job_id: int) -> bool:
    """avisar_si_lote_terminado para el lote del trabajo `job_id`, si es de uno. Nunca lanza."""
    try:
        from ..database import connect
        conn = connect()
        try:
            row = conn.execute("SELECT lote_id FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
        finally:
            conn.close()
    except Exception:
        logging.getLogger("emuwarez.notifications").exception("No se pudo leer el lote de la subida %s", job_id)
        return False
    return notify_if_batch_finished(row["lote_id"] if row else None)


def cancel_batch(conn: sqlite3.Connection, batch_id: str, *, pending_only: bool = True) -> dict:
    """Cancela lo que queda del lote. Primero los que esperan en la cola, todos de una vez y antes de sacarlos de la
    puerta: así ninguno toma la plaza que deja otro. Un trabajo que ya había arrancado entre la lectura y la
    escritura no se toca (cancel_upload_job lo cancelaría como lo que es ahora, y eso ya no es «pendiente»).
    Con `solo_pendientes=False`, después también los que se preparan o suben, por el camino de siempre."""
    from .upload_execution import append_upload_log, cancel_upload_job
    from .upload_queue import retirar_de_la_cola
    from .upload_states import ACTIVE_JOB_STATUSES, escribir_estado

    now = datetime.now(timezone.utc).isoformat()
    heads = _heads(conn, batch_id)
    cancelled: list[int] = []
    untouched = 0
    for job in heads:
        if job.get("status") != "queued":
            continue
        if escribir_estado(job["id"], desde={"queued"}, status="cancelled", stage="cancelled", finished_at=now,
                           conn=conn):
            cancelled.append(job["id"])
        else:
            untouched += 1
    for job_id in cancelled:
        retirar_de_la_cola(job_id)
        append_upload_log(job_id, "info", i18n.t("Subida cancelada con el resto del lote mientras esperaba turno."),
                          stream="system")

    if not pending_only:
        # Las que ya estaban en marcha y también las que arrancaron entre la lectura y la escritura de arriba.
        untouched = 0
        done = set(cancelled)
        for job in heads:
            if job["id"] in done or job.get("status") not in ACTIVE_JOB_STATUSES:
                continue
            # cancel_upload_job relee el estado: una que acaba de terminar ya no se toca.
            if cancel_upload_job(job["id"], conn=conn).get("ok"):
                cancelled.append(job["id"])
            else:
                untouched += 1
    if cancelled:
        # Si con esto no queda nada en marcha, el lote ha terminado (también si se ha cancelado entero).
        notify_if_batch_finished(batch_id)
    return {"canceladas": len(cancelled), "intactas": untouched}


def retry_failed(conn: sqlite3.Connection, batch_id: str, *, from_start: bool = False) -> dict:
    """Reencola, en el orden del lote, cada elemento fallido o cancelado (también los que paró el freno, que quedan
    cancelados). El reintento sigue en el lote. Uno que ya tiene otra subida en marcha se salta con su motivo."""
    from .upload_queue import queue_retry_for_job
    from .upload_states import RETRYABLE_STATUSES

    enqueued: list[int] = []
    skipped: list[dict] = []
    for job in _heads(conn, batch_id):
        if job.get("status") not in RETRYABLE_STATUSES:
            continue
        result = queue_retry_for_job(job["id"], conn=conn, desde_el_principio=from_start)
        if result.get("status") == "queued" and result.get("job"):
            enqueued.append(result["job"]["id"])
        else:
            skipped.append({"job_id": job["id"], "title": job.get("title"),
                            "errors": result.get("errors") or [i18n.t("No se pudo reintentar.")]})
    return {"reintentadas": len(enqueued), "saltadas": skipped}


# ── El freno del lote ───────────────────────────────────────────────
#
# Un fallo sistémico (eMuwarez caído, qBittorrent mal, una clave que ya no vale) haría fallar el resto del lote uno
# tras otro, con un aviso por subida. Cuando una punta del lote acaba `failed`, se miran las puntas ya terminadas por
# orden de fin (finished_at, y el id para desempatar): si los FAILURES_IN_A_ROW_TO_STOP últimos fallos que cuentan
# tienen el mismo motivo y al lote le quedan puntas en cola, esas no se lanzan. Las que se preparan o suben siguen.
#
# - Un fallo «por elemento» (PER_ITEM_FAILURE_MARKERS) no dice nada del resto: ni cuenta ni corta la racha. Una
#   completada la corta. Las canceladas (también las que para el freno) se saltan.
# - Las paradas quedan `cancelled` con stage STAGE_BATCH_STOPPED y el motivo en error_message: no llegaron a empezar
#   (como las de «Cancelar pendientes»), «Reintentar fallidas» ya relanza las canceladas, la racha ya se las salta y
#   no salen como «Subida fallida» en «Necesita atención» del Panel.
# - Decide uno solo: decidir y cancelar las de la cola van bajo _FRENO, un candado del proceso. Otro fallo que se
#   evalúe a la vez espera y ya no encuentra nada en cola, así que no para dos veces ni avisa dos veces. Una que no se
#   pudo cancelar sigue en cola y el siguiente fallo la vuelve a mirar. Un reintento es una fila nueva: si la racha
#   vuelve, el lote se puede parar otra vez.
# - enqueue_batch mira la racha antes de crear cada trabajo, bajo el mismo candado: si los primeros ya han fallado
#   seguidos mientras se encolaban los demás, el resto se salta en vez de lanzarse.
# - La racha es de cada tracker: un lote a varios no para las subidas a uno porque otro esté caído.
# - Lo dispara _notify_upload_failed (upload_execution/estado.py), por donde pasa todo fallo de una subida: _fail de
#   la preparación y las cuatro salidas fallidas de Uploadrr. reconcile_interrupted_jobs, al arrancar, no pasa
#   por ahí, y su motivo tampoco cuenta.

FAILURES_IN_A_ROW_TO_STOP = 5
# La fase de las puntas que para el freno (status 'cancelled'): así se distinguen de una cancelación a mano.
STAGE_BATCH_STOPPED = "lote_parado"
# Serializa el freno entero (decidir → cancelar las de la cola → sacarlas de la puerta) y, en enqueue_batch, «mirar la
# racha + crear el trabajo». Vale porque el servidor es un solo proceso (CLAUDE.md: sin más workers de uvicorn).
# Reentrante: un fallo síncrono dentro de queue_upload_for_item que llegue al freno desde el mismo hilo no se bloquea.
_BRAKE = threading.RLock()
_MAX_REASON = 200

# Fallos que solo dicen algo del propio elemento. Se buscan sin distinguir mayúsculas en la primera línea de
# error_message; un mensaje que junta varios motivos con «; » solo es «por elemento» si lo son todos (el que junta
# una clave que falta con la nomenclatura bloqueada sí cuenta). No hay una categoría guardada del fallo: es el texto.
#
# Los nuestros: los que escribe la preparación (upload_queue._fail, a veces con lo que devuelven upload_preflight y
# season_pack). test_batch_brake.py comprueba que cada uno sigue apareciendo en el código: si cambias el mensaje,
# cambia la marca.
# Each with its English and Catalan: the message is written in the interface language (test_i18n.py checks both).
_APP_MARKERS: tuple[tuple[str, str, str], ...] = (
    ("no tiene un elemento de biblioteca asociado", "has no library item", "no té cap element de biblioteca associat"),
    ("ya no existe en la biblioteca", "is no longer in the library", "ja no existeix a la biblioteca"),
    ("El ítem no está disponible localmente", "The item is not available locally", "L'element no està disponible localment"),
    ("El ítem no tiene ruta de archivo registrada", "The item has no file path recorded", "L'element no té cap ruta de fitxer registrada"),
    ("La temporada no tiene ningún episodio disponible", "The season has no episode available", "La temporada no té cap episodi disponible"),
    ("no es accesible", "is not accessible", "no és accessible"),  # el archivo, o el de un capítulo del pack
    ("MediaInfo no pudo leer", "MediaInfo could not read", "MediaInfo no ha pogut llegir"),
    ("mkvtoolnix no pudo leer", "mkvtoolnix could not read", "mkvtoolnix no ha pogut llegir"),
    ("Hay errores en la propuesta de nomenclatura", "There are errors in the naming proposal", "Hi ha errors en la proposta de nomenclatura"),
    ("Error aplicando la nomenclatura", "Error applying the naming", "Error en aplicar la nomenclatura"),
    ("No se pudo aplicar la nomenclatura", "Could not apply the naming", "No s'ha pogut aplicar la nomenclatura"),
    (" es de la subida #", " belongs to upload #", " és de la pujada #"),  # su carpeta en subidas es de otra subida que la siembra
    (" no tiene el tipo «", " does not have the type “", " no té el tipus «"),  # uploadrr_contract.motivo_sin_tipo: esa copia, no el lote
    # reconcile_interrupted_jobs: la aplicación se paró; no habla de eMuwarez ni del resto del lote.
    ("Interrumpido al pararse la aplicación", "Interrupted when the application stopped", "Interromput en aturar-se l'aplicació"),
)
# Los de Uploadrr, tal como los imprime (son la primera línea que deja upload_result_parser.build_error_summary):
# los títulos de panel de sus comprobaciones previas (src/utils/checks.py) y lo que eMuwarez rechaza por el propio
# torrent. Contrato con Uploadrr: si cambia el texto allí, cambia aquí.
_UPLOADRR_MARKERS: tuple[str, ...] = (
    "Potential duplicate on",
    "Exact size match",
    "Banned group on",
    "Banned content on",
    "Unknown type on",
    "TMDb ID not found",
    "has already been taken",  # el nombre ya está en eMuwarez
    "trump",  # eMuwarez rechaza una copia peor que la que ya tiene
)
PER_ITEM_FAILURE_MARKERS: tuple[str, ...] = tuple(m for markers in _APP_MARKERS for m in markers) + _UPLOADRR_MARKERS
_FOLDED_MARKERS = tuple(m.casefold() for m in PER_ITEM_FAILURE_MARKERS)


def failure_reason(error_message: str | None) -> str | None:
    """El motivo con el que se comparan los fallos del lote: la primera línea no vacía de error_message, recortada.
    None si es un fallo por elemento (no cuenta para el freno) o no hay motivo."""
    first = next((line.strip() for line in (error_message or "").splitlines() if line.strip()), "")
    if not first:
        return None
    parts = [p.strip().casefold() for p in first.split("; ") if p.strip()]
    if all(any(m in part for m in _FOLDED_MARKERS) for part in parts):
        return None
    return first[:_MAX_REASON]


def stop_text(reason: str) -> str:
    """El error_message de cada punta que para el freno."""
    return i18n.t("Lote parado: {n} fallos seguidos por «{reason}»", n=FAILURES_IN_A_ROW_TO_STOP, reason=reason)


def _stop_sentence(text: str, stops: int) -> str:
    """La línea del aviso (y del resumen del lote) que dice que se paró, cuántas no empezaron y cómo relanzarlas."""
    return (i18n.t("{text}. 1 subida no llegó a empezar; «Reintentar fallidas» la relanza.", text=text) if stops == 1
            else i18n.t("{text}. {n} subidas no llegaron a empezar; «Reintentar fallidas» las relanza.", text=text,
                        n=stops))


def _for_tracker(heads: list[dict], tracker: str) -> list[dict]:
    return [p for p in heads if (p.get("tracker") or trackers.POR_DEFECTO) == tracker]


def _stopped_by_brake(heads: list[dict]) -> list[dict]:
    return [p for p in heads if p.get("status") == "cancelled" and p.get("stage") == STAGE_BATCH_STOPPED]


def _failure_streak(heads: list[dict]) -> str | None:
    """El motivo si los últimos FAILURES_IN_A_ROW_TO_STOP fallos que cuentan, por orden de fin, lo comparten y
    ninguna completada los corta. None si no."""
    finished = sorted((p for p in heads if p.get("status") in ("completed", "failed")),
                      key=lambda p: (p.get("finished_at") or "", p["id"]))
    reasons: list[str] = []
    for p in reversed(finished):
        if p.get("status") == "completed":
            break
        reason = failure_reason(p.get("error_message"))
        if reason is None:
            continue
        reasons.append(reason)
        if len(reasons) == FAILURES_IN_A_ROW_TO_STOP:
            break
    if len(reasons) == FAILURES_IN_A_ROW_TO_STOP and len(set(reasons)) == 1:
        return reasons[0]
    return None


def _decide_stop(conn: sqlite3.Connection, batch_id: str, job_id: int) -> tuple[str, list[int]] | None:
    """(motivo, ids de las puntas en cola que hay que parar) si el fallo de `job_id` completa la racha. None si no
    toca parar. Se llama bajo _FRENO."""
    all_heads = _heads(conn, batch_id)
    own = next((p for p in all_heads if p["id"] == job_id), None)
    heads = _for_tracker(all_heads, own.get("tracker") or trackers.POR_DEFECTO) if own else all_heads
    pending = [p["id"] for p in heads if p.get("status") == "queued"]
    # El fallo que dispara tiene que contar: uno por elemento no cambia la racha.
    if (len(heads) <= 1 or not own or own.get("status") != "failed" or not pending
            or failure_reason(own.get("error_message")) is None):
        return None
    reason = _failure_streak(heads)
    return (reason, pending) if reason else None


def _stop_pending(conn: sqlite3.Connection, pending: list[int], reason: str) -> list[int]:
    """Como «Cancelar pendientes»: todas de una vez y antes de sacarlas de la puerta, así ninguna toma la plaza que
    deja otra. Una que arrancó entre la decisión y la escritura sigue su curso; una cuya escritura falla sigue en
    cola (el siguiente fallo la vuelve a mirar) y no para a las demás. Se llama bajo _FRENO."""
    from .upload_execution import append_upload_log
    from .upload_queue import retirar_de_la_cola
    from .upload_states import escribir_estado

    now = datetime.now(timezone.utc).isoformat()
    text = stop_text(reason)
    stops: list[int] = []
    for job_id in pending:
        try:
            if escribir_estado(job_id, desde={"queued"}, status="cancelled", stage=STAGE_BATCH_STOPPED,
                               finished_at=now, error_message=text, conn=conn):
                stops.append(job_id)
        except Exception:
            logger.exception("Freno del lote: no se pudo parar la subida %s; sigue en cola", job_id)
    for job_id in stops:
        try:
            retirar_de_la_cola(job_id)
            append_upload_log(job_id, "warning",
                              i18n.t("{text}. No llegó a empezar: «Reintentar fallidas» en el lote la relanza.",
                                     text=text),
                              stream="system")
        except Exception:
            logger.exception("Freno del lote: no se pudo sacar de la cola la subida %s", job_id)
    return stops


def _notify_stop(conn: sqlite3.Connection, batch_id: str, reason: str, stops: int) -> None:
    """Un solo aviso. Con «Una por lote», la parada hace terminar el lote (o terminará con la última en marcha) y lo
    cuenta su resumen. Con «Una por subida», un aviso «Lote parado» del tipo de las subidas fallidas: lo reciben los
    canales que reciben esas, y abre Subidas filtrada por el lote. Las paradas no avisan una a una."""
    from .notification_center import emit

    if notifies_per_batch(conn):
        notify_if_batch_finished(batch_id)
        return
    emit(conn, "upload_failed", i18n.t("Lote parado"),
         _stop_sentence(stop_text(reason), stops) + "\n" + i18n.t("Lote {batch_id}.", batch_id=batch_id),
         level="error", entity_type="upload_lote", entity_id=int(batch_id, 16))


def brake_if_systemic_failure(job_id: int) -> int:
    """El freno del lote, tras escribir el `failed` de `job_id` (ver arriba). Devuelve cuántas puntas en cola ha
    parado. Nunca lanza."""
    try:
        from ..database import connect
        conn = connect()
        try:
            row = conn.execute("SELECT lote_id FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
            batch_id = row["lote_id"] if row else None
            if not is_valid_batch_id(batch_id):
                return 0
            with _BRAKE:
                decision = _decide_stop(conn, batch_id, job_id)
                if decision is None:
                    return 0
                reason, pending = decision
                stops = _stop_pending(conn, pending, reason)
            logger.warning("Lote %s parado tras %d fallos seguidos por «%s»: %d subida(s) en cola no se lanzan",
                           batch_id, FAILURES_IN_A_ROW_TO_STOP, reason, len(stops))
            if stops:
                try:
                    _notify_stop(conn, batch_id, reason, len(stops))
                except Exception:
                    logging.getLogger("emuwarez.notifications").exception(
                        "No se pudo avisar de la parada del lote %s", batch_id)
            return len(stops)
        finally:
            conn.close()
    except Exception:
        logger.exception("No se pudo comprobar el freno del lote de la subida %s", job_id)
        return 0


def delete_batch(conn: sqlite3.Connection, batch_id: str) -> dict:
    """«Borrar lote»: borra cada elemento terminado del lote (completado, fallido o cancelado) por el mismo camino que
    «Borrar» en una fila suelta (delete_upload_job), así que se va la cadena de intentos entera del elemento, también
    los de otros lotes o sueltos (D5), y sus enlaces en la carpeta de subidas si nadie más los usa. Los que siguen en
    cola, preparándose o subiendo no se tocan: se cuentan en `en_curso`. Nunca toca el fichero de la biblioteca."""
    from .upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job
    from .upload_states import ACTIVE_JOB_STATUSES

    deleted = attempts = in_progress = 0
    for job in _heads(conn, batch_id):
        if job.get("status") in ACTIVE_JOB_STATUSES:
            in_progress += 1
            continue
        result = delete_upload_job(job["id"], confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)
        if result.get("ok"):
            deleted += 1
            attempts += len(result.get("deleted_job_ids") or [])
        elif result.get("error") == "invalid_status":
            # Algún intento de su cadena volvió a la cola entre la lectura y el borrado: se deja, como en una suelta.
            in_progress += 1
        # not_found: otra cadena ya se la llevó (o un borrado a la vez); no queda nada que contar.
    return {"borradas": deleted, "intentos": attempts, "en_curso": in_progress}


class BatchRejected(Exception):
    """El lote entero no se puede encolar (falta una clave, Uploadrr no está): cada elemento fallaría igual."""

    def __init__(self, reasons: list[str]):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


_UNEXPECTED_ERROR = i18n.N_("Error inesperado al encolarlo; mira el registro.")


def _blocked(item_id: int, tracker_ids: list[str], *reasons: str) -> list[dict]:
    """El elemento se salta, con el mismo motivo, para cada tracker de `tracker_ids`."""
    return [{"item_id": item_id, "tracker": t, "status": "blocked", "job_id": None, "errors": list(reasons)}
            for t in tracker_ids]


def _first_failure(check_results: dict) -> str:
    for c in check_results.get("checks") or []:
        if c.get("status") == "fail":
            return f"{c.get('label')}: {c.get('message')}" if c.get("message") else str(c.get("label"))
    return i18n.t("No pasó las comprobaciones previas.")


def _request_for(conn: sqlite3.Connection, item_id: int, tracker: str) -> int | None:
    """Sin petición elegida (un lote desde Biblioteca): la abierta de ese tracker que cubre el elemento, si hay una
    sola. Enlazarla es un extra: si falla la búsqueda, el elemento se sube igual, sin petición."""
    from .requests import peticion_que_enlazar
    try:
        return peticion_que_enlazar(conn, item_id, tracker)
    except Exception:
        logger.exception("No se pudo buscar la petición del elemento %s; se sube sin enlazar", item_id)
        return None


def _skipped_by_brake(item_id: int, tracker_ids: list[str], stopped: dict[str, str]) -> list[dict]:
    """El elemento, saltado para cada tracker con el texto de su propia parada."""
    return [r for t in tracker_ids for r in _blocked(item_id, [t], stopped[t])]


def _enqueue_one(conn: sqlite3.Connection, entry: dict, batch_id: str, seen: set[int], seasons: set[int],
                 tracker_ids: list[str], stopped: dict[str, str], common: dict) -> list[dict]:
    """Un elemento del lote, un trabajo por tracker. Todo lo que puede saltarlo va antes de escribir nada: guardar
    `campos` caduca la propuesta vigente del elemento, y hacerlo para uno que luego se salta cambiaría el nombre de su
    subida en marcha. Las comprobaciones van con las normas del primer tracker que lo admite (sin ninguno, del primero,
    y dicen por qué); a los que no lo admiten no va.
    `parados` (tracker → texto de su parada) es del lote entero: un tracker que se para aquí ya no vuelve."""
    from .emu_catalog import motivo_ya_lo_tiene
    from .library import get_library_item
    from .tracker_rules import rules_for_upload
    from .source_assistant import update_nomenclature_fields_preview
    from .nomenclature import save_manual_nomenclature_fields
    from .upload_checks import run_upload_checks
    from .upload_queue import queue_upload_for_item, trabajo_activo

    item_id = int(entry["item_id"])
    if item_id in seen:
        return _blocked(item_id, tracker_ids, i18n.t("Repetido en el lote."))
    seen.add(item_id)
    row = conn.execute("SELECT id, item_type, parent_id FROM library_items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        return _blocked(item_id, tracker_ids, i18n.t("El elemento ya no está en la biblioteca."))
    kind = row["item_type"]
    if kind not in BATCH_KINDS:
        return _blocked(item_id, tracker_ids,
                        i18n.t("Elige sus temporadas.") if kind == "series"
                        else i18n.t("No se sube por lotes ({kind}).", kind=kind))
    if kind == "episode" and row["parent_id"] in seasons:
        return _blocked(item_id, tracker_ids, i18n.t("Su temporada ya va en el lote."))
    checks = entry.get("checks") or {}
    if not checks.get("ready"):
        return _blocked(item_id, tracker_ids, _first_failure(checks))
    item = get_library_item(conn, item_id)
    # A pack's edits come from the wizard, a file's from its `campos` (saved below only if not skipped).
    fields = entry.get("campos") or {}
    edits = entry if kind == "season" else fields
    tag = edits.get("tag")
    source = edits.get("source")
    rules = {t: rules_for_upload(conn, item, t, languages=entry.get("idiomas"), tag=tag,
                                 source_override=source) for t in tracker_ids}
    accepting = [t for t in tracker_ids if rules[t].permitido] or tracker_ids[:1]
    from .upload_queue import _aviso_incierta, _find_latest_job_for_item, _peticion_de_su_tracker

    def uncertain() -> dict[str, str]:
        # La última subida a ese tracker quedó incierta: en un lote no se pregunta, se salta.
        return {t: notice for t in tracker_ids
                if (notice := _aviso_incierta(_find_latest_job_for_item(conn, item_id, t), t))}

    if kind != "season":
        # El castellano de una película o un capítulo no se vuelve a mirar al correr el trabajo (solo los packs):
        # no basta con lo que dice el navegador. Es barato: abrir el fichero y leer columnas. Con las normas del
        # primero que lo admite, como las comprobaciones del navegador, y con el Source que se va a guardar (`campos`
        # se escribe más abajo): el de la propuesta vigente puede ser otro. Uno que ya lo tiene (`omitir`), con la
        # última subida incierta o parado por el freno no va a recibirlo: sus normas no deciden mientras quede otro.
        heads = _heads(conn, batch_id)
        failing = (t for t in tracker_ids if _failure_streak(_for_tracker(heads, t)))
        out = {*entry.get("omitir", ()), *uncertain(), *stopped, *failing}
        judge = next((t for t in accepting if t not in out), accepting[0])
        content = run_upload_checks(conn, item_id, scope="content", tracker=judge,
                                    ajustes={**({"source": source} if source else {}),
                                             **({"tag": tag} if tag is not None else {})} or None)
        if not content.get("ready"):
            return _blocked(item_id, tracker_ids, _first_failure(content))
    if trabajo_activo(conn, item_id):
        return _blocked(item_id, tracker_ids, i18n.t("Ya hay una subida en curso para este contenido."))

    # La elegida, para la subida a su tracker; las demás, la abierta del suyo si hay una sola.
    chosen = entry.get("request_item_id")
    open_requests = {t: _peticion_de_su_tracker(conn, chosen, t) or _request_for(conn, item_id, t) for t in tracker_ids}
    # «¿Ya está parado el lote?» y crear el trabajo, sin que el freno se cuele entre medias (ver _FRENO). Antes de
    # escribir nada: un elemento que se salta no cambia su propuesta de nomenclatura.
    with _BRAKE:
        heads = _heads(conn, batch_id)
        for t in tracker_ids:
            if t not in stopped and (reason := _failure_streak(_for_tracker(heads, t))):
                stopped[t] = stop_text(reason)
                logger.warning("Lote %s: %s en %s; no se encola el resto para él", batch_id, stopped[t], t)
        # Más los que no lo admiten y los que ya lo tienen (`omitir`): si no queda ninguno, tampoco se escribe nada.
        skips = {**{t: rules[t].motivo for t in tracker_ids if t not in accepting},
                 **{t: motivo_ya_lo_tiene(trackers.obtener(t)) for t in entry.get("omitir", ()) if t in tracker_ids},
                 **uncertain(),
                 **stopped}
        if len(skips) == len(tracker_ids):
            return _skipped_by_brake(item_id, tracker_ids, skips)
        if fields and kind != "season":
            preview = update_nomenclature_fields_preview(item_id, fields, conn=conn)
            save_manual_nomenclature_fields(item_id, fields, preview, conn=conn)
        results: list[dict] = []
        # En el orden dado: cada uno espera al anterior del mismo contenido y reutiliza su preparación.
        for tracker in tracker_ids:
            if tracker in skips:
                results += _blocked(item_id, [tracker], skips[tracker])
                continue
            try:
                result = queue_upload_for_item(
                    item_id, request_item_id=open_requests[tracker], checks=checks,
                    # El proveedor solo cuenta en un pack; el de una película va dentro de `campos`.
                    provider_override=entry.get("provider") if kind == "season" else None,
                    # Lo editado a mano de un pack en el asistente; un fichero suelto lo lleva en `campos`.
                    **({"source_override": entry.get("source"), "tag_override": entry.get("tag"),
                        "title_override": entry.get("title"), "idiomas_audio": entry.get("idiomas")}
                       if kind == "season" else {}),
                    lote_id=batch_id, tracker=tracker, conn=conn, **common,
                )
            except Exception:
                # Las de los trackers anteriores ya están en la cola: solo esta se da por saltada.
                logger.exception("Lote %s: no se pudo encolar el elemento %s a %s", batch_id, item_id, tracker)
                result = {"errors": [i18n.t(_UNEXPECTED_ERROR)]}
            job = result.get("job") or {}
            if result.get("status") != "queued":
                results += _blocked(item_id, [tracker], *(result.get("errors") or [i18n.t("No se pudo encolar.")]))
            else:
                results.append({"item_id": item_id, "tracker": tracker, "status": "queued", "job_id": job.get("id"),
                                "errors": []})
    return results


def enqueue_batch(conn: sqlite3.Connection, entries: list[dict],
                  tracker_ids: Iterable[str] = (trackers.POR_DEFECTO,), *, maximum: int = MAX_BATCH_ITEMS,
                  anonymous: bool | None = None, personal_release: bool | None = None,
                  description: str | None = None, personal_signature: bool = False, batch_id: str | None = None,
                  intake_approval: str = "manual") -> dict:
    """Encola varias subidas como un lote, en el orden dado (el de la cola), una por elemento y tracker de
    `tracker_ids` (eMuwarez primero y los demás en su orden; `checks` son las comprobaciones con las normas del
    primero que admite el elemento). Cada elemento es `{item_id, request_item_id?, checks, campos?, provider?, omitir?}`:
    `request_item_id` la petición que cubre (la que eligió el Panel; sin ella, la abierta del elemento si hay una sola,
    ver requests.peticion_que_enlazar), `checks` el resultado de las comprobaciones que vio el usuario, `campos` el
    juego completo de campos de nomenclatura (película o capítulo, solo si la interfaz sugirió un proveedor),
    `provider` el proveedor elegido para un pack, `omitir` los trackers cuyo catálogo local ya lo tiene (se salta para
    ellos). Un elemento que no se puede subir se salta con su motivo y el resto sigue; uno que un tracker no admite por
    sus idiomas se salta solo para ese. Si mientras se encola el freno de un tracker ya ve una
    racha de fallos (los primeros fallaron seguidos por el mismo motivo), ese elemento y los que quedan se saltan para
    él con «Lote parado: …». Si no se encola ninguno, no queda lote (`lote_id` None).

    Una tanda del asistente («Subir todas») entra por aquí también, con `maximo` mayor: cada pack puede llevar además
    lo editado a mano (`source`, `tag`, `title`, `idiomas`), y todas sus subidas las marcas del Resumen (`anonimo`,
    `personal_release`) y su `descripcion`. `batch_id`: the batch's id, when the caller has to find its jobs later
    (a new one otherwise)."""
    from .upload_queue import _season_upload_preconditions

    if not 1 <= len(entries) <= maximum:
        raise ValueError(i18n.t("Un lote lleva entre 1 y {maximum} elementos.", maximum=maximum))
    common = {"anonimo": anonymous, "personal_release": personal_release, "descripcion": description,
              "personal_signature": personal_signature}
    if intake_approval != "manual":
        common["intake_approval"] = intake_approval
    # eMuwarez primero, como en el Resumen.
    tracker_ids = sorted(dict.fromkeys(tracker_ids), key=lambda t: t != trackers.POR_DEFECTO)
    # Lo que haría fallar a todos en segundos, mirado una vez por tracker antes de crear nada.
    reasons: list[str] = []
    for tracker in tracker_ids:
        reason = trackers.motivo_para_no_subir(conn, tracker)
        reasons += [reason] if reason else _season_upload_preconditions(conn, tracker)
    if reasons:
        raise BatchRejected(list(dict.fromkeys(reasons)))

    ids = sorted({int(e["item_id"]) for e in entries})
    seasons = {row[0] for row in conn.execute(
        f"SELECT id FROM library_items WHERE item_type = 'season' AND id IN ({','.join('?' * len(ids))})", ids)}
    batch_id = batch_id or new_batch_id()
    seen: set[int] = set()
    results: list[dict] = []
    stopped: dict[str, str] = {}
    for entry in entries:
        if len(stopped) == len(tracker_ids):
            # El freno ya saltó en todos: el resto no se crea (ni se lanza), con el motivo de cada parada.
            results += _skipped_by_brake(int(entry["item_id"]), tracker_ids, stopped)
            continue
        try:
            result = _enqueue_one(conn, entry, batch_id, seen, seasons, tracker_ids, stopped, common)
            conn.commit()
        except Exception:
            logger.exception("Lote %s: no se pudo encolar el elemento %s", batch_id, entry.get("item_id"))
            conn.rollback()
            result = _blocked(int(entry["item_id"]), tracker_ids, i18n.t(_UNEXPECTED_ERROR))
        results += result
    enqueued_jobs = sum(1 for r in results if r["status"] == "queued")
    return {"lote_id": batch_id if enqueued_jobs else None, "encolados": enqueued_jobs,
            "saltados": len(results) - enqueued_jobs, "resultados": results}

"""Reintento, cancelación y borrado de trabajos de subida."""
from __future__ import annotations

import os
import signal
import time

from .comun import (CONFIRMATION_TOKEN, DELETE_CONFIRMATION_TOKEN, ETAPA_ESPERANDO_TURNO, _get_db_conn, _now, logger,
                    mensaje_incierto, mensaje_ya_subido, resultado_incierto, torrent_ya_subido)
from .concurrencia import _upload_concurrency_gate
from .consultas import build_uploadrr_execution_command, get_upload_job, tracker_del_trabajo
from .ejecucion import start_upload_job
from .procesos import _PROCESOS, _PROCESOS_LOCK, _detener_proceso, _pid_es_de_este_job
from .registro import append_upload_log
from ..events import EVENT_UPLOAD_STATUS, publish
from ..trackers import POR_DEFECTO
from ..upload_states import PREPARATORY_STATUSES
from ...i18n import t
from ...integrations.base import texto_de_error


def retry_upload_job(
    job_id: int,
    *,
    dry_run: bool = True,
    start: bool = False,
    confirmation: str | None = None,
    wait: bool = False,
    confirmar_incierta: bool = False,
) -> dict:
    """Create a new upload_job as a retry of job_id.

    Only allowed for failed/cancelled jobs.
    Never mutates the original job.
    """
    conn = _get_db_conn()
    try:
        original = get_upload_job(job_id, conn=conn)
        if not original:
            return {
                "ok": False,
                "action": "blocked",
                "error": "not_found",
                "message": t("Job {job_id} no encontrado.", job_id=job_id),
                "job_id": job_id,
            }

        # This legacy shortcut creates a ready job without passing through the queue's source checks.
        if original.get("intake_approval", "manual") != "manual":
            from ..intake_folder import approval_error
            return {"ok": False, "action": "blocked", "error": "blocked", "message": approval_error(),
                    "job_id": job_id}

        status = original.get("status", "")
        if status not in ("failed", "cancelled"):
            return {
                "ok": False,
                "action": "blocked",
                "error": "invalid_status",
                "message": t("Solo se puede reintentar un job en estado failed/cancelled. Estado actual: {status}",
                             status=status),
                "job_id": job_id,
            }
        if torrent_ya_subido(original):
            return {
                "ok": False,
                "action": "blocked",
                "error": "blocked",
                "message": mensaje_ya_subido(original, tracker_del_trabajo(original).nombre),
                "job_id": job_id,
            }

        # Build command preview from original job
        cmd_preview: str | None = None
        try:
            cmd = build_uploadrr_execution_command(original, conn=conn)
            cmd_preview = cmd.get("command_preview")
        except Exception:
            pass

        if dry_run:
            return {
                "ok": True,
                "action": "dry_run",
                "dry_run": True,
                "job_id": job_id,
                "original_status": status,
                "retry_count_would_be": (original.get("retry_count") or 0) + 1,
                "command_preview": cmd_preview,
                "message": t("Dry-run: no se ha creado ni ejecutado ningún job nuevo."),
                "error": None,
            }

        if not start:
            return {
                "ok": False,
                "action": "blocked",
                "dry_run": False,
                "error": "blocked",
                "job_id": job_id,
                "message": t("Se requiere start=true para reintentar."),
            }

        if confirmation != CONFIRMATION_TOKEN:
            return {
                "ok": False,
                "action": "blocked",
                "dry_run": False,
                "error": "confirmation_required",
                "job_id": job_id,
                "message": t('Se requiere confirmación exacta: "{token}".', token=CONFIRMATION_TOKEN),
            }

        if resultado_incierto(original) and not confirmar_incierta:
            return {
                "ok": False,
                "action": "blocked",
                "dry_run": False,
                "error": "incierta",
                "job_id": job_id,
                "message": mensaje_incierto(tracker_del_trabajo(original).nombre),
            }

        # Check and insert in one write transaction, like the queue's retry: two retries at once could both pass the
        # checks and start the same content twice, or open a second tip in the chain.
        now = _now()
        retry_count = (original.get("retry_count") or 0) + 1
        prior_isolation = conn.isolation_level
        conn.isolation_level = None
        try:
            conn.execute("BEGIN IMMEDIATE")
            motivo = _retry_blocked_reason(conn, job_id, original, confirmar_incierta)
            if motivo:
                conn.execute("ROLLBACK")
                return {
                    "ok": False,
                    "action": "blocked",
                    "dry_run": False,
                    "error": "blocked",
                    "job_id": job_id,
                    "message": motivo,
                }
            # Sin huellas no se sabe si la biblioteca tiene aún el archivo con que se preparó, ni si la calidad es la suya.
            if original.get("library_item_id") and not original.get("huellas_preparacion_json"):
                conn.execute("ROLLBACK")
                return {
                    "ok": False,
                    "action": "blocked",
                    "error": "sin_huellas",
                    "message": t("No consta con qué archivo se preparó esta subida: vuelve a crearla."),
                    "dry_run": False,
                    "job_id": job_id,
                }
            cur = conn.execute(
                """INSERT INTO upload_jobs
                   (library_item_id, request_item_id, request_title, request_url,
                    title, path,
                    source_path, prepared_path, uploadrr_command_json, nomenclature_snapshot_json,
                    status, stage, retry_of_job_id, retry_count, tracker, descripcion, personal_signature, trailer, huellas_preparacion_json,
                    reanuda_uploadrr, pasos_uploadrr_json, copia_de_job_id,
                    created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ready', 'preflight', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    original.get("library_item_id"),
                    original.get("request_item_id"),
                    original.get("request_title"),
                    original.get("request_url"),
                    original.get("title", ""),
                    original.get("path", ""),
                    original.get("source_path"),
                    original.get("prepared_path"),
                    original.get("uploadrr_command_json"),
                    # The name the prepared file carries: where an older command without `tag` gets its group from.
                    original.get("nomenclature_snapshot_json"),
                    job_id,
                    retry_count,
                    # El reintento va al mismo tracker que el original.
                    original.get("tracker") or POR_DEFECTO,
                    original.get("descripcion"),
                    original.get("personal_signature", 0),
                    original.get("trailer"),
                    # Con qué originales se preparó: validate_upload_job_start no arranca si la biblioteca ya tiene otros.
                    original.get("huellas_preparacion_json"),
                    # With another tracker's file it still takes that one's torrent: hashing it again could break it.
                    original.get("reanuda_uploadrr") or 0,
                    original.get("pasos_uploadrr_json"),
                    original.get("copia_de_job_id"),   # which upload's torrent it takes (_base_sources)
                    now,
                    now,
                ),
            )
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.isolation_level = prior_isolation
        new_job_id = cur.lastrowid

        append_upload_log(
            new_job_id, "info",
            t("Retry del job {job_id} (intento {n}).", job_id=job_id, n=retry_count),
            stream="system",
        )

        # Start the new job
        try:
            result = start_upload_job(
                new_job_id,
                dry_run=False,
                start=True,
                confirmation=CONFIRMATION_TOKEN,
                conn=conn,
                wait=wait,
            )
        except Exception:
            _fail_unstarted_retry(new_job_id, t("No se pudo iniciar la subida."))
            raise
        if result.get("action") != "started":
            # A 'ready' row that never starts could be neither cancelled nor deleted, and would block the next retry.
            _fail_unstarted_retry(new_job_id, "; ".join(result.get("errors") or [])
                                  or result.get("message") or t("No se pudo iniciar la subida."))
        result["retry_of_job_id"] = job_id
        result["retry_count"] = retry_count
        result["new_job_id"] = new_job_id
        return result
    finally:
        conn.close()


def _retry_blocked_reason(conn, job_id: int, original: dict, confirmar_incierta: bool = False) -> str | None:
    """Why `original` cannot be retried right now, checked inside the retry's write transaction; None if it can."""
    from ..upload_queue import _motivo_reintento_ahora, other_live_job_for_content, resend_running_for_content, \
        trabajo_activo
    # The tracker checks before the transaction read an older snapshot: its worker may have recorded the tracker's
    # acceptance (or a send cut off) since, and released the content, so the live-job check below lets it through.
    ahora = get_upload_job(job_id, conn=conn)
    if not ahora:  # deleted since: the retry would hang from a row that is gone
        return t("Job {job_id} no encontrado.", job_id=job_id)
    if motivo := _motivo_reintento_ahora(ahora, confirmar_incierta):
        return motivo
    # A resend to qBittorrent of this or another upload of the same content uses the same file and tmp/<name>.
    reenvio = resend_running_for_content(conn, job_id)
    if reenvio:
        return t("La subida #{job_id} del mismo contenido se está reenviando a qBittorrent; "
                 "reinténtala cuando termine.", job_id=reenvio["id"])
    activa = trabajo_activo(conn, original.get("library_item_id")) or other_live_job_for_content(conn, job_id)
    if activa:
        return t("Ya hay una subida en curso para este contenido (job {job_id}).", job_id=activa["id"])
    # Only the tip of the chain: retrying an earlier attempt opened a second tip for the same upload.
    hijo = conn.execute("SELECT id FROM upload_jobs WHERE retry_of_job_id = ? ORDER BY id DESC LIMIT 1",
                        (job_id,)).fetchone()
    if hijo:
        return t("Ya se reintentó (subida #{job_id}): reintenta el último intento de la cadena.", job_id=hijo[0])
    return None


def _fail_unstarted_retry(job_id: int, motivo: str) -> None:
    """Marks a retry row that start_upload_job refused as failed, so it can be retried, cancelled or deleted."""
    from ..upload_states import escribir_estado
    try:
        # Only while still in preflight: another /start may already own it (ready/waiting for its turn).
        if escribir_estado(job_id, desde={"ready"}, desde_etapa="preflight", status="failed", stage="failed",
                           finished_at=_now(),
                           error_message=motivo[:2000]):
            append_upload_log(job_id, "error", motivo, stream="system")
    except Exception:
        # The original error matters more than this bookkeeping.
        from .comun import logger
        logger.exception("Reintento %s: no se pudo marcar como fallido", job_id)


def cancel_upload_job(job_id: int, conn=None) -> dict:
    """Cancela un trabajo como lo que sea ahora (en cola, esperando turno, preparándose o subiendo). Cancelar no
    avisa de la subida; pero si era lo último que quedaba de un lote, con «Una por lote» sale el aviso del lote."""
    resultado = _cancelar(job_id, conn)
    if resultado.get("ok"):
        from ..batches import notify_if_its_batch_finishes
        notify_if_its_batch_finishes(job_id)
    return resultado


def _cancelar(job_id: int, conn=None, *, en_traspaso: bool = False) -> dict:
    """cancel_upload_job sin el aviso del lote. `en_traspaso`: it was seen preparing and has moved on since."""
    from ..upload_states import escribir_estado
    own = conn is None
    conn = conn or _get_db_conn()
    try:
        job = get_upload_job(job_id, conn=conn)
        if not job:
            return {"ok": False, "message": t("Job {job_id} no encontrado.", job_id=job_id), "job_id": job_id}

        status = job.get("status", "")

        if status == "queued":
            # En cola: aún no se ha tocado ningún fichero. Primero la fila, y
            # luego se saca de la cola; si justo le tocaba plaza, su hilo ve
            # el 'cancelled' al empezar y la suelta sin hacer nada. La escritura
            # solo cae si sigue en 'queued': si avanzó entre la lectura y aquí,
            # se cancela como lo que es ahora (un 'running' necesita matar el proceso).
            from ..upload_states import escribir_estado
            if not escribir_estado(job_id, desde={"queued"}, status="cancelled", stage="cancelled",
                                   finished_at=_now(), conn=conn):
                return _cancelar(job_id, conn=conn)
            from ..upload_queue import retirar_de_la_cola
            retirar_de_la_cola(job_id)
            append_upload_log(job_id, "info", t("Subida cancelada mientras esperaba turno en la cola."), stream="system")
            return {"ok": True, "message": t("Subida cancelada."), "job_id": job_id}

        if status == "ready" and job.get("stage") == ETAPA_ESPERANDO_TURNO:
            # Arranque directo esperando plaza: aún no hay proceso. La escritura
            # solo cae si sigue en 'ready'; si justo entró y ya está en marcha,
            # se cancela como lo que es ahora.
            from ..upload_states import escribir_estado
            if not escribir_estado(job_id, desde={"ready"}, status="cancelled", stage="cancelled",
                                   finished_at=_now(), conn=conn):
                return _cancelar(job_id, conn=conn)
            _upload_concurrency_gate.retirar_si_espera(job_id)
            append_upload_log(job_id, "info", t("Subida cancelada mientras esperaba turno; no se lanza."),
                              stream="system", conn=conn)
            return {"ok": True, "message": t("Subida cancelada."), "job_id": job_id}

        if en_traspaso and status == "ready" and job.get("stage") == "preflight":
            # Seen preparing, then handed to ready before its start claims a slot: no process yet. (A 'ready' row
            # that nothing is starting is still not cancellable.) Only while still there; one that moved on meanwhile
            # is cancelled as what it is now (a completed one keeps its outcome).
            if not escribir_estado(job_id, desde={"ready"}, desde_etapa="preflight", status="cancelled",
                                   stage="cancelled", finished_at=_now(), conn=conn):
                return _cancelar(job_id, conn=conn, en_traspaso=True)
            append_upload_log(job_id, "info", t("Subida cancelada mientras esperaba turno; no se lanza."),
                              stream="system", conn=conn)
            return {"ok": True, "message": t("Subida cancelada."), "job_id": job_id}

        if status == "staging":
            # Nada que señalar (ni subproceso ni temporizador), solo se marca
            # la fila. Ya no se crean jobs en 'staging' (era del modo
            # Automático, retirado), pero una base anterior puede tener alguno
            # atascado ahí y tiene que poder cancelarse.
            # Only while still staging: one that moved on meanwhile is cancelled as what it is now.
            if not escribir_estado(job_id, desde={"staging"}, status="cancelled", stage="cancelled",
                                   finished_at=_now(), conn=conn):
                return _cancelar(job_id, conn=conn)
            append_upload_log(job_id, "info", t("Subida automática cancelada mientras se preparaba."), stream="system")
            return {"ok": True, "message": t("Subida cancelada."), "job_id": job_id}

        if status == "preparing":
            # Preparando: puede estar renombrando ficheros o remuxeando, y
            # abortar a media faena dejaría un .tmp suelto o un fichero a
            # medio renombrar. Así que no se interrumpe: se marca la fila y el
            # trabajo se rinde en el siguiente punto limpio, entre fases
            # (upload_queue._mark comprueba el estado antes de avanzar).
            #
            # Y si el proceso YA no existe —la aplicación se paró a mitad—
            # esto es lo único que desatasca el job: antes se quedaba en
            # 'preparing' para siempre, sin botón que lo tocara.
            # Only while still preparing: one that reached 'running' meanwhile needs its process signalled.
            if not escribir_estado(job_id, desde={"preparing"}, status="cancelled", stage="cancelled",
                                   finished_at=_now(), conn=conn):
                return _cancelar(job_id, conn=conn, en_traspaso=True)
            append_upload_log(
                job_id, "info",
                t("Cancelación solicitada durante la preparación. Si el proceso sigue vivo, "
                  "terminará el paso en curso y se detendrá; si ya no existe, el job queda "
                  "cancelado y se puede reintentar."),
                stream="system",
            )
            return {
                "ok": True,
                "message": t("Subida cancelada. Se detendrá al terminar el paso en curso."),
                "job_id": job_id,
            }

        if status != "running":
            return {
                "ok": False,
                "message": t("El job no está en ejecución (status={status}). No hay proceso que cancelar.", status=status),
                "job_id": job_id,
            }

        nombre = tracker_del_trabajo(job).nombre
        if job.get("post_iniciado_at") and not job.get("torrent_subido"):
            append_upload_log(job_id, "info", t("Se está enviando a {name}: se espera su respuesta antes de parar.", name=nombre),
                              stream="system", conn=conn)
            job = _esperar_respuesta_del_tracker(job_id, conn)
            if job.get("status") != "running":
                return _cancelar(job_id, conn=conn)  # terminó mientras se esperaba: se cancela como lo que es ahora
        incierta = bool(job.get("post_iniciado_at")) and not job.get("torrent_subido")

        # La marca, antes de parar el proceso: si muere primero, su hilo da la subida por fallida y avisa.
        # Only while still running: one that finished meanwhile keeps its outcome.
        if not escribir_estado(
            job_id, desde={"running"},
            status="cancelled",
            stage="cancelled",
            finished_at=_now(),
            conn=conn,
            **({"error_message": mensaje_incierto(nombre)} if incierta else {}),
        ):
            return _cancelar(job_id, conn=conn)
        if incierta:
            append_upload_log(job_id, "warning", mensaje_incierto(nombre), stream="system", conn=conn)
        pid = job.get("process_id")
        cancelled = False
        with _PROCESOS_LOCK:
            proc = _PROCESOS.get(job_id)
        if proc is not None:
            cancelled = _detener_proceso(proc)
            if cancelled:
                append_upload_log(
                    job_id, "info",
                    t("SIGTERM enviado al grupo del proceso {pid}.", pid=proc.pid),
                    stream="system",
                    conn=conn,
                )
        elif pid and not _pid_es_de_este_job(pid, job):
            append_upload_log(
                job_id, "warning",
                t("No se señala el PID {pid}: no se puede comprobar que siga siendo el Uploadrr de este job.", pid=pid),
                stream="system",
                conn=conn,
            )
        elif pid:
            # Lo lanzó otro proceso (el CLI): solo se conoce su PID, que es el de su grupo.
            try:
                os.killpg(pid, signal.SIGTERM)
                cancelled = True
                append_upload_log(
                    job_id, "info",
                    t("SIGTERM enviado al grupo del proceso {pid}.", pid=pid),
                    stream="system",
                    conn=conn,
                )
            except (ProcessLookupError, PermissionError) as exc:
                append_upload_log(
                    job_id, "warning",
                    t("No se pudo enviar SIGTERM al PID {pid}: {error}", pid=pid, error=texto_de_error(exc)),
                    stream="system",
                    conn=conn,
                )

        append_upload_log(job_id, "info", t("Job marcado como cancelado."), stream="system")

        return {
            "ok": True,
            "message": t("Job cancelado. Señal enviada al proceso.") if cancelled
            else t("Job cancelado. El proceso puede no estar activo."),
            "job_id": job_id,
        }
    finally:
        if own:
            conn.close()


# Lo que espera Cancelar a que el tracker conteste un envío en curso: eMuwarez suele tardar unos segundos.
ESPERA_ENVIO = 15


def _esperar_respuesta_del_tracker(job_id: int, conn) -> dict:
    """El trabajo cuando el tracker contesta (se borra `post_iniciado_at` o llega `torrent_subido`), deja de estar en
    marcha o pasan ESPERA_ENVIO segundos."""
    limite = time.monotonic() + ESPERA_ENVIO
    while True:
        job = get_upload_job(job_id, conn=conn) or {}
        if (job.get("status") != "running" or not job.get("post_iniciado_at") or job.get("torrent_subido")
                or time.monotonic() >= limite):
            return job
        time.sleep(0.25)


def retry_chain_ids(job_id: int, conn) -> list[int]:
    """Todos los intentos de la misma subida, entrando por cualquiera de ellos.

    Se sube por retry_of_job_id hasta el intento original y luego se baja
    recogiendo todo lo que cuelga de él. El control de visitados no es
    decorativo: una fila que se apuntara a sí misma, o un ciclo por datos
    corruptos, colgaría el bucle.
    """
    visto: set[int] = {job_id}
    raiz = job_id
    while True:
        fila = conn.execute("SELECT retry_of_job_id FROM upload_jobs WHERE id = ?", (raiz,)).fetchone()
        padre = fila["retry_of_job_id"] if fila else None
        if padre is None or padre in visto:
            break
        visto.add(padre)
        raiz = padre

    ids: list[int] = []
    pendientes = [raiz]
    while pendientes:
        actual = pendientes.pop()
        if actual in ids:
            continue
        ids.append(actual)
        for fila in conn.execute("SELECT id FROM upload_jobs WHERE retry_of_job_id = ?", (actual,)).fetchall():
            pendientes.append(fila["id"])
    return ids


def _ya_no_esta(ruta: str) -> bool:
    """Solo si el sistema dice que no existe: un error de permisos o de E/S no es «borrado»."""
    try:
        os.lstat(ruta)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


# Estado: los enlaces de la carpeta de subidas que sembraba una subida ya borrada cuando otra aún apuntaba a ellos.
ENLACES_SEMBRADOS_SIN_FILA = "enlaces_sembrados_sin_fila"
# State: the links of deleted uploads still to be removed ({"quitar", "siembra"}), written with the deletion of their
# rows and cleared once they are. It only outlives a deletion when the app stopped or that write failed in between, or
# when a link could not be removed: the next deletion, or the next start, tries those again.
ENLACES_POR_QUITAR = "enlaces_por_quitar"


def quitar_enlaces_pendientes(conn, recien: frozenset[str] = frozenset()) -> None:
    """Remove the links ENLACES_POR_QUITAR lists that nothing uses. Under LINKS_LOCK, with their rows already gone:
    what is in use is what the other rows use, the remembered seeding links and what the deleted ones seeded
    (qBittorrent still seeds from there). One left from before (not in `recien`, the ones of the deletion under way)
    also stays while any row points at it: a later upload may have prepared the same path since."""
    from .. import upload_folder
    from ...database import get_json_state, set_json_state
    pendientes = get_json_state(conn, ENLACES_POR_QUITAR)
    if not pendientes:
        return
    # One that was cut while being sent counts as using it: it may be on its tracker.
    filas = conn.execute("SELECT prepared_path, status NOT IN ('cancelled', 'failed') OR torrent_subido = 1 "
                         "OR post_iniciado_at IS NOT NULL AS usa FROM upload_jobs WHERE prepared_path IS NOT NULL").fetchall()
    en_uso = set(get_json_state(conn, ENLACES_SEMBRADOS_SIN_FILA) or []) | set(pendientes["siembra"]) | {
        f["prepared_path"] for f in filas if f["usa"]}
    # By where it is, not how it is spelled: the same uploads folder may be configured through an alias.
    en_uso_aqui = {upload_folder.same_place(r) for r in en_uso if r}
    apuntados = {upload_folder.same_place(f["prepared_path"]) for f in filas if f["prepared_path"]}
    quedan = []
    for ruta in pendientes["quitar"]:
        # El archivo de un elemento que vive en la carpeta de subidas (instancias «Up») no es un enlace.
        propio = conn.execute(
            "SELECT 1 FROM library_items WHERE prepared_path = ? LIMIT 1", (ruta,)).fetchone() \
            or upload_folder.holds_library_files(conn, ruta)
        # Nor is a tracker's folder, though a pack from before had its name: other uploads seed from it, on record or not.
        propio = propio or upload_folder.is_shared_folder(ruta)
        if upload_folder.same_place(ruta) not in (en_uso_aqui if ruta in recien else apuntados | en_uso_aqui) \
                and not propio and not upload_folder.delete_from_uploads(ruta) \
                and upload_folder.in_uploads_folder(ruta) and not _ya_no_esta(ruta):
            quedan.append(ruta)  # a permission or I/O error, not one already gone or outside the uploads folder
    # Those left are not in "siembra", so it has done its job: kept, it would protect a path nobody seeds any more.
    set_json_state(conn, ENLACES_POR_QUITAR, {"quitar": quedan, "siembra": []} if quedan else None)
    conn.commit()


def _copy_of_adopted(conn, chain: list[int]) -> int | None:
    """A copy that keeps a row of `chain` from being deleted, or None. The record of an upload made outside eMuwarr
    (`adoptada_qbit_hash`) is what its copies to other trackers check against (adopted_ancestor_id: its torrent's
    pieces, your uploads there), through every copy between them: such a record, or a copy coming from one, goes only
    after its own copies."""
    from ..upload_queue import adopted_ancestor_id
    copias = conn.execute(
        f"SELECT j.id, MIN(c.id) FROM upload_jobs j JOIN upload_jobs c ON c.copia_de_job_id = j.id "
        f"WHERE j.id IN ({','.join('?' * len(chain))}) GROUP BY j.id ORDER BY j.id", chain).fetchall()
    return next((c for j, c in copias if adopted_ancestor_id(conn, j) is not None), None)


def _copy_first(job_id: int, copy_id: int) -> dict:
    return {
        "ok": False,
        "error": "invalid_status",
        "message": t("La subida #{copy_id} es una copia de esta a otro tracker y sale de una subida hecha fuera "
                     "de eMuwarr, que se comprueba con este registro: bórrala antes.", copy_id=copy_id),
        "job_id": job_id,
    }


def _cadena_a_borrar(conn, job_id: int) -> tuple[list[int], list[int], list[int]]:
    """(the whole retry chain, the rows deleted, the ones kept): another upload that reached its tracker is only
    deleted by entering through it (see delete_upload_job)."""
    cadena = retry_chain_ids(job_id, conn=conn)
    subidas = {f["id"] for f in conn.execute(
        f"SELECT id FROM upload_jobs WHERE id IN ({','.join('?' * len(cadena))}) "
        "AND (status = 'completed' OR torrent_subido = 1)", cadena)}
    chain = [i for i in cadena if i == job_id or i not in subidas]
    return cadena, chain, [i for i in cadena if i not in chain]


def _motivo_para_no_borrar(conn, job_id: int, cadena: list[int], chain: list[int]) -> dict | None:
    """The refusal when something in the chain is still live, or None.

    A preparatory row (PREPARATORY_STATUSES: a 'ready' one nothing will start, a CLI preflight) does not block:
    the interface hides them, so it could never be cancelled or deleted, and it kept the visible chain from going.
    A direct start waiting for its slot ('ready' at ETAPA_ESPERANDO_TURNO) does, and so does one a worker of
    this process still owns (_condicion_activa)."""
    preparatorios = sorted(PREPARATORY_STATUSES)
    vivos = conn.execute(
        f"SELECT id, status FROM upload_jobs WHERE id IN ({','.join('?' * len(cadena))}) "
        "AND status NOT IN ('cancelled', 'failed', 'completed') "
        f"AND (status NOT IN ({','.join('?' * len(preparatorios))}) OR (status = 'ready' AND stage = ?))",
        (*cadena, *preparatorios, ETAPA_ESPERANDO_TURNO),
    ).fetchall()
    if vivos:
        estados = ", ".join(sorted({str(r["status"]) for r in vivos}))
        return {
            "ok": False,
            "error": "invalid_status",
            "message": t("Solo se pueden borrar subidas terminadas: completadas, canceladas o fallidas "
                         "(status={status}).", status=estados),
            "job_id": job_id,
        }
    # Una cancelada cuyo hilo aún termina el paso en curso sigue escribiendo en su fila y en la carpeta de subidas.
    from ..upload_queue import _condicion_activa
    condicion, parametros = _condicion_activa()
    if conn.execute(f"SELECT 1 FROM upload_jobs WHERE id IN ({','.join('?' * len(cadena))}) AND {condicion}",
                    (*cadena, *parametros)).fetchone():
        return {
            "ok": False,
            "error": "invalid_status",
            "message": t("La subida aún está terminando el paso en curso; bórrala en un momento."),
            "job_id": job_id,
        }
    # Un reenvío a qBittorrent en marcha escribe en su registro y en su fila.
    if conn.execute(
        f"SELECT 1 FROM upload_jobs WHERE id IN ({','.join('?' * len(chain))}) AND reenvio_qbit_estado = 'en_curso'",
        chain,
    ).fetchone():
        return {
            "ok": False,
            "error": "reenvio_en_curso",
            "message": t("Se está reenviando a qBittorrent; espera a que termine para borrarla."),
            "job_id": job_id,
        }
    return None


def delete_upload_job(job_id: int, confirmation: str | None = None, conn=None) -> dict:
    """Permanently remove a job and everything registered about it (logs,
    artifacts) — never the real media file, which lives in Radarr/Sonarr's own
    library and this app never touches.

    Only allowed for a TERMINAL status: 'cancelled', 'failed' or 'completed'.
    A job still queued/staging/preparing/running has to be cancelled first
    (there's a live subprocess/timer to stop, which this never does). A hidden
    preparatory row nothing is starting goes with its chain (_motivo_para_no_borrar).

    'completed' entra porque borrar el registro de una subida que salió bien
    no deshace nada: el torrent ya está en eMuwarez y el archivo sigue en su
    sitio. Lo que se borra es el historial en esta aplicación.
    Borra la CADENA DE INTENTOS entera, no solo el job que se le pasa: cada
    "Reintentar" crea una fila nueva que apunta a la anterior, así que una
    subida con 5 reintentos son 6 filas. Antes se borraban de una en una,
    empezando obligatoriamente por la última (borrar una con un reintento
    posterior se rechazaba), así que quitar del historial una subida que
    había costado varios intentos pedía pulsar Borrar seis veces. La tabla
    ya las enseña como una sola fila con sus intentos anidados, y eso es lo
    que se borra: la fila que se ve.

    Da igual por qué intento de la cadena se entre, se resuelve entera. Si
    alguno sigue vivo (en cola, preparando o subiendo) no se borra nada:
    hay un proceso en marcha que esto no sabe parar, y hacerlo a medias
    dejaría la cadena rota.

    Lo que no se borra nunca de rebote es OTRA subida que llegó a eMuwarez
    (completada, o con el torrent ya subido): cada «Subir» del mismo título
    se encadena a su subida anterior, así que borrar un segundo intento
    fallido se llevaba también la subida buena. Esa solo se borra entrando
    por ella.
    """
    own = conn is None
    conn = conn or _get_db_conn()
    try:
        job = get_upload_job(job_id, conn=conn)
        if not job:
            return {"ok": False, "error": "not_found", "message": t("Job {job_id} no encontrado.", job_id=job_id), "job_id": job_id}

        if confirmation != DELETE_CONFIRMATION_TOKEN:
            return {
                "ok": False,
                "error": "confirmation_required",
                "message": t("Confirmación requerida: {token}", token=DELETE_CONFIRMATION_TOKEN),
                "job_id": job_id,
            }

        cadena, chain, conservadas = _cadena_a_borrar(conn, job_id)
        motivo = _motivo_para_no_borrar(conn, job_id, cadena, chain)
        if motivo is not None:
            return motivo
        copia = _copy_of_adopted(conn, chain)
        if copia is not None:
            return _copy_first(job_id, copia)

        # Las carpetas de enlaces de los packs. Solo borra enlaces: los ficheros de verdad siguen en la carpeta de
        # Sonarr, que es la gracia de todo esto (ver services/upload_folder.py). Y solo si la ruta está dentro de la
        # carpeta de subidas, así que un prepared_path que apunte a la biblioteca no se toca.
        #
        # Se quedan los que usa cualquier subida completada (qBittorrent siembra de ahí, también si se canceló o
        # falló después de subir el torrent: eso lo dice `torrent_subido`) o todavía viva (se está preparando o
        # subiendo), sea de esta cadena o de otra: los intentos fallidos suelen apuntar al mismo enlace. A hidden
        # preparatory attempt of the chain being deleted is neither (_motivo_para_no_borrar let it through).
        #
        # Order: the rows are checked again and deleted under the write lock first, and only once that commits are
        # the links removed, so a refused deletion never leaves its rows pointing at removed links. All of it under
        # LINKS_LOCK, so no preparation records a path in between; the write lock is taken inside LINKS_LOCK (as
        # preparations do), never the other way round.
        from .. import upload_folder
        from ..upload_folder import LINKS_LOCK
        from ...database import get_json_state, set_json_state
        marcas = ",".join("?" * len(chain))
        with LINKS_LOCK:
            # Disk probes before the write lock (a disk that is not mounted can be slow to answer): which remembered
            # seeding links, and which links of this chain, are gone from disk. Only this function writes the list,
            # under LINKS_LOCK, so it does not change before the transaction reads it again.
            sin_fila = set(get_json_state(conn, ENLACES_SEMBRADOS_SIN_FILA) or [])
            rutas_cadena = {f[0] for f in conn.execute(
                f"SELECT prepared_path FROM upload_jobs WHERE id IN ({marcas}) AND prepared_path IS NOT NULL", chain)}
            # Each by its own uploads folder (one per disk with UPLOADRR_EXTRA_UPLOADS_DIRS): a disk that is not
            # mounted right now (missing, or its bare empty directory) says nothing about what is gone, and neither
            # does a folder no longer configured.
            desaparecidas = {r for r in sin_fila | rutas_cadena
                             if upload_folder.folder_reachable(upload_folder.configured_root_of(r) or "")
                             and _ya_no_esta(r)}
            conn.commit()
            conn.execute("BEGIN IMMEDIATE")
            try:
                # Checked again where the rows go: a copy queued since the first check (its enqueue checks its source
                # under the same lock) keeps them, and a retry or a start that committed after the first check would
                # otherwise be deleted mid-run, or left pointing at a deleted row.
                cadena_ahora, chain_ahora, _ = _cadena_a_borrar(conn, job_id)
                motivo = _motivo_para_no_borrar(conn, job_id, cadena_ahora, chain_ahora)
                if motivo is None and (cadena_ahora, chain_ahora) != (cadena, chain):
                    motivo = {"ok": False, "error": "invalid_status", "job_id": job_id,
                              "message": t("La subida ha cambiado mientras se borraba; vuelve a intentarlo.")}
                if motivo is None and (copia := _copy_of_adopted(conn, chain)) is not None:
                    motivo = _copy_first(job_id, copia)
                if motivo is not None:
                    conn.rollback()
                    return motivo
                filas = conn.execute(
                    f"SELECT prepared_path, status, torrent_subido FROM upload_jobs WHERE id IN ({marcas})",
                    chain).fetchall()
                # Lo que sembraba una subida ya borrada y otra subida aún apuntaba (la misma, a otro tracker):
                # qBittorrent sigue sembrando de ahí aunque la fila que lo decía ya no esté.
                sembradas = [f["prepared_path"] for f in filas
                             if f["prepared_path"] and (f["status"] == "completed" or f["torrent_subido"])]
                compartidas = {f["prepared_path"] for f in conn.execute(
                    f"SELECT prepared_path FROM upload_jobs WHERE prepared_path IN ({','.join('?' * len(sembradas))}) "
                    f"AND id NOT IN ({marcas}) AND status != 'completed' AND torrent_subido = 0",
                    (*sembradas, *chain))} if sembradas else set()
                # One on an extra uploads folder is remembered even with no other row: that disk can go away, and
                # while it is gone neither the folder scan nor any row would show that qBittorrent seeds from it (a
                # pack's symlinks to the main disk's episodes, which must then not be edited).
                compartidas |= {r for r in sembradas
                                if upload_folder.configured_root_of(r) not in (None, upload_folder.UPLOADS_ROOT)}
                # Los que ya no están en disco (se borró el torrent con sus datos) dejan de apuntarse; con la carpeta
                # de subidas fuera de alcance, o sin poder mirar, no se sabe, y se quedan.
                ahora = (sin_fila | compartidas) - desaparecidas
                conn.execute(f"DELETE FROM upload_artifacts WHERE upload_job_id IN ({marcas})", chain)
                conn.execute(f"DELETE FROM upload_job_logs WHERE upload_job_id IN ({marcas})", chain)
                conn.execute(f"UPDATE filesystem_operations SET upload_job_id = NULL WHERE upload_job_id IN ({marcas})",
                             chain)
                # Las que se quedan cuelgan ahora de su antepasada más cercana que también se queda (o de ninguna).
                padre_de = {f["id"]: f["retry_of_job_id"] for f in conn.execute(
                    f"SELECT id, retry_of_job_id FROM upload_jobs WHERE id IN ({','.join('?' * len(cadena))})",
                    cadena)}
                for conservada in conservadas:
                    padre = padre_de.get(conservada)
                    while padre in chain:
                        padre = padre_de.get(padre)
                    if padre != padre_de.get(conservada):
                        conn.execute("UPDATE upload_jobs SET retry_of_job_id = ? WHERE id = ?", (padre, conservada))
                conn.execute(f"DELETE FROM upload_jobs WHERE id IN ({marcas})", chain)
                if ahora != sin_fila:
                    set_json_state(conn, ENLACES_SEMBRADOS_SIN_FILA, sorted(ahora))
                # The links to remove once this commits, on record in case the app stops before they are.
                previos = get_json_state(conn, ENLACES_POR_QUITAR) or {"quitar": [], "siembra": []}
                quitar = {f["prepared_path"] for f in filas if f["prepared_path"]} | set(previos["quitar"])
                if quitar:
                    set_json_state(conn, ENLACES_POR_QUITAR, {
                        "quitar": sorted(quitar), "siembra": sorted(sin_fila | set(sembradas) | set(previos["siembra"]))})
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            try:
                quitar_enlaces_pendientes(conn, frozenset(f["prepared_path"] for f in filas if f["prepared_path"]))
            except Exception:  # the upload is deleted; the next deletion or start removes them
                conn.rollback()
                logger.warning("No se pudieron quitar los enlaces de una subida borrada", exc_info=True)
        for borrada in chain:
            publish(EVENT_UPLOAD_STATUS, {"job_id": borrada})

        mensaje = (t("Subida eliminada.") if len(chain) == 1
                   else t("Subida eliminada, con sus {n} reintento(s).", n=len(chain) - 1))
        if conservadas:
            mensaje += (t(" Se conserva la subida #{job_id}, que llegó a su tracker.", job_id=conservadas[0])
                        if len(conservadas) == 1
                        else t(" Se conservan {n} subidas que llegaron a su tracker.", n=len(conservadas)))
        return {"ok": True, "message": mensaje, "job_id": job_id, "deleted_job_ids": chain,
                "kept_job_ids": conservadas}
    finally:
        if own:
            conn.close()

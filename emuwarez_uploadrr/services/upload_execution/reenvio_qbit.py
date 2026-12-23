"""«Reenviar a qBittorrent»: vuelve a añadir el torrent de una subida que ya está en su tracker (eMuwarez, N.O.B.S,
Milnueve: el de la subida), sin subir nada.

No crea otra fila (contaría doble en el Panel, el seeding, los reintentos y los lotes): el reenvío vive en dos
columnas de la subida original (`reenvio_qbit_estado`, `reenvio_qbit_at`) y escribe en su registro. Su `status`,
`finished_at`, `result_url`, el tráiler y los avisos no se tocan.

No pasa por «Subidas en paralelo»: no sube ni hashea nada aquí (un .torrent de eMuwarez y esperar a que qBittorrent
compruebe los ficheros) y la puerta da turno por id, así que el id de una subida vieja se colaría en la cola.
"""
from __future__ import annotations

import logging
import os
import threading
import time

from ...i18n import t
from .. import seeding_qbit
from ..events import EVENT_UPLOAD_STATUS, publish
from ..upload_states import RETRYABLE_STATUSES
from ..settings import key_withheld
from ..trackers import EMU, motivo_para_no_subir, pause_reason
from ..uploadrr_contract import RUNTIME_EMU, get_runtime_settings
from ..uploadrr_events import (
    EventState, EventFollower, delete_file, failure_message, prepare_file, without_events,
)
from ..uploadrr_progress import parse_uploadrr_progress
from ..structured_log import duration_ms, log_event
from .comun import QBIT_AÑADIDO, _collect_secrets, _get_db_conn, _now, logger, mensaje_qbit_fallo, redact_secrets
from .config import (
    borrar_config_de_la_subida,
    delete_tracker_files,
    preparar_config_de_la_subida,
    prepare_tracker_files,
    sin_config_por_subida,
)
from .consultas import build_uploadrr_execution_command, get_upload_job, tracker_del_trabajo
from .ejecucion import _lanzar_uploadrr, _leer_y_esperar, _soltar_proceso
from .progreso import mark_phase_done
from .registro import append_upload_log
from ...integrations.base import texto_de_error

EN_CURSO, OK, FALLIDO = "en_curso", "ok", "fallido"
# Uploadrr espera hasta 30 min a que qBittorrent compruebe los ficheros (un pack grande en disco lento): algo más.
_TIMEOUT = 35 * 60
# Writing the final state: attempts and base pause (seconds) when the DB is busy.
_STATE_WRITE_ATTEMPTS = 5
_STATE_WRITE_PAUSE = 2.0


def _motivo_para_no_reenviar(job: dict | None) -> tuple[str, str] | None:
    """(error, mensaje) si esa subida no se puede reenviar; None si se puede."""
    if not job:
        return "not_found", t("Subida no encontrada.")
    nombre = tracker_del_trabajo(job).nombre
    # También la que falló o se canceló con el torrent ya en su tracker: reintentarla chocaría con ese torrent.
    if job.get("status") != "completed" and not (job.get("status") in RETRYABLE_STATUSES and job.get("torrent_subido")):
        return "invalid_status", t("Solo se reenvía a qBittorrent una subida que ya está en {tracker}.", tracker=nombre)
    if not job.get("result_torrent_id"):
        return "sin_torrent_id", t("La subida no tiene apuntado el id de su torrent en {tracker}.", tracker=nombre)
    if not job.get("prepared_path") or not os.path.exists(job["prepared_path"]):
        return "sin_ficheros", t("Los ficheros de la subida ya no están en la carpeta de subidas.")
    if job.get("reenvio_qbit_estado") == EN_CURSO:
        return "en_curso", t("Ya se está reenviando a qBittorrent.")
    return None


def _other_live_job_reason(conn, job_id: int) -> tuple[str, str] | None:
    """A live (or resending) upload of the same content uses the same file and Uploadrr `tmp/<name>`: a resend
    at the same time would run over it, like two uploads would (see upload_queue._anterior_en_curso)."""
    from ..upload_queue import _local_content_owners, other_live_job_for_content
    other = (get_upload_job(job_id, conn=conn) if job_id in _local_content_owners()
             else other_live_job_for_content(conn, job_id))
    if other is None:
        return None
    return "otra_en_marcha", t("La subida #{job_id} ({tracker}) del mismo contenido está en marcha y usa el mismo "
                               "fichero; reenvía cuando termine.", job_id=other["id"],
                               tracker=tracker_del_trabajo(other).nombre)


def puede_reenviar_qbit(job: dict) -> bool:
    return _motivo_para_no_reenviar(job) is None


def reenvio_posible(job: dict) -> bool:
    """Whether «Reenviar a qBittorrent» can work for `job` at all: like puede_reenviar_qbit, but a resend already
    running does not count against it (it is that same resend)."""
    motivo = _motivo_para_no_reenviar(job)
    return motivo is None or motivo[0] == "en_curso"


def _escribir_estado(job_id: int, estado: str, *, solo_si_libre: bool = False, conn=None) -> bool:
    """El único sitio que escribe `reenvio_qbit_estado` (salvo el arranque, ver reconcile_interrupted_jobs).
    `solo_si_libre` lo toma solo si la subida sigue terminada y no hay otro reenvío en curso."""
    condicion, extra = "", ()
    if solo_si_libre:
        # Check and claim in one statement (see upload_queue.content_busy_sql).
        from ..upload_queue import content_busy_sql
        libre, extra = content_busy_sql()
        condicion = (" AND status IN ('completed', 'failed', 'cancelled') AND reenvio_qbit_estado IS NOT 'en_curso'"
                     f" AND {libre}")
    propia = conn is None
    conn = conn or _get_db_conn()
    try:
        cur = conn.execute(
            f"UPDATE upload_jobs SET reenvio_qbit_estado = ?, reenvio_qbit_at = ? WHERE id = ?{condicion}",
            (estado, _now(), job_id, *extra),
        )
        conn.commit()
    finally:
        if propia:
            conn.close()
    if cur.rowcount:
        if estado != EN_CURSO:
            from ..upload_queue import wake_upload_dispatcher
            wake_upload_dispatcher()
        publish(EVENT_UPLOAD_STATUS, {"job_id": job_id})
    return cur.rowcount > 0


def reenviar_a_qbittorrent(job_id: int, *, conn=None, wait: bool = False) -> dict:
    """Comprueba que se puede, marca 'en_curso' y lanza Uploadrr con `--solo-cliente` en un hilo.
    Devuelve {ok, error, message}. `wait` espera a que termine (tests)."""
    propia = conn is None
    conn = conn or _get_db_conn()
    try:
        job = get_upload_job(job_id, conn=conn)
        motivo = _motivo_para_no_reenviar(job)
        if motivo is None:  # Uploadrr downloads the .torrent from the tracker
            tracker = tracker_del_trabajo(job)
            if paused := pause_reason(conn, tracker):
                motivo = "en_pausa", paused
            elif key_withheld(conn, tracker):
                motivo = "sin_clave", motivo_para_no_subir(conn, tracker.id)
        if motivo is None and get_runtime_settings(conn)["runtime_type"] != RUNTIME_EMU:
            motivo = "unsupported_runtime", t("Reenviar a qBittorrent necesita runtime_type={runtime}.", runtime=RUNTIME_EMU)
        if motivo is None:
            motivo = _other_live_job_reason(conn, job_id)
        if motivo is not None:
            return {"ok": False, "error": motivo[0], "message": motivo[1]}
        torrent_id = str(job["result_torrent_id"])
        cmd = build_uploadrr_execution_command(job, conn=conn, solo_cliente=torrent_id)
        secrets = _collect_secrets(conn)
        if not _escribir_estado(job_id, EN_CURSO, solo_si_libre=True, conn=conn):
            # Lost a race: another resend of this upload, or another upload of the same content, got there first.
            lost = _other_live_job_reason(conn, job_id) or ("en_curso", t("Ya se está reenviando a qBittorrent."))
            return {"ok": False, "error": lost[0], "message": lost[1]}
    finally:
        if propia:
            conn.close()
    hilo = threading.Thread(target=_reenviar, args=(job_id, torrent_id, cmd, secrets, tracker_del_trabajo(job)),
                            daemon=True)
    # Before the thread starts, so its end or fail line can't come first.
    log_event(logger, "qbit_resend", "start", "Reenvío a qBittorrent", job=job_id, torrent=torrent_id)
    try:
        hilo.start()
    except RuntimeError as exc:
        # Without a thread nobody would clear 'en_curso': the upload couldn't be deleted or restored until a restart.
        log_event(logger, "qbit_resend", "fail", "Reenvío a qBittorrent: no se pudo arrancar el hilo",
                  level=logging.ERROR, job=job_id, torrent=torrent_id, error=texto_de_error(exc))
        mensaje = t("No se pudo arrancar el reenvío: el sistema no admite más hilos. Inténtalo de nuevo.")
        try:
            append_upload_log(job_id, "error", mensaje, stream="system")
        except Exception:
            logger.warning("Reenvío %s: no se pudo registrar el fallo al arrancar", job_id, exc_info=True)
        _write_final_state(job_id, FALLIDO)
        return {"ok": False, "error": "sin_hilo", "message": mensaje}
    if wait:
        hilo.join()
    return {"ok": True, "error": None, "message": t("Reenviando a qBittorrent.")}


def _avisar_de_qbit(job_id: int, line: str, secrets: list[str]) -> None:
    """Lo que Uploadrr dice de qBittorrent, en una línea clara del registro."""
    try:
        marca = parse_uploadrr_progress(line)
        if not marca or marca[0] != "qbittorrent_add" or marca[2] is None:
            return
        if marca[2]:
            append_upload_log(job_id, "info", t(QBIT_AÑADIDO), stream="system")
        elif "Torrent client add failed:" in line:
            motivo = redact_secrets(line.split("Torrent client add failed:", 1)[1].strip(), secrets)
            append_upload_log(job_id, "error", t("qBittorrent: falló al añadir el torrent ({reason}).", reason=motivo),
                              stream="system")
        elif "INCORRECT QBIT LOGIN CREDENTIALS" in line:
            append_upload_log(job_id, "error", t("qBittorrent: credenciales incorrectas. Revisa la configuración de "
                                                 "qBittorrent en Ajustes."), stream="system")
    except Exception:
        logger.exception("Reenvío %s: no se pudo registrar lo que dijo qBittorrent", job_id)


def _lanzar(job_id: int, torrent_id: str, cmd: dict, secrets: list[str], destino=EMU) -> tuple[str, str]:
    """Prepara el config de la subida, lanza Uploadrr y espera. Devuelve (resultado, línea final del registro).
    `destino`: el tracker de la subida."""
    nombre = destino.nombre
    append_upload_log(job_id, "info", t("Reenvío a qBittorrent: se vuelve a añadir el torrent {torrent_id} de "
                                        "{tracker}, sin subir nada.", torrent_id=torrent_id, tracker=nombre),
                      stream="system")
    append_upload_log(job_id, "info", f"Comando: {redact_secrets(cmd.get('command_preview', ''), secrets)}",
                      stream="system")
    cwd = cmd.get("cwd") or "."
    proc = None
    eventos_ruta = cmd.get("eventos")
    estado = EventState() if eventos_ruta else None
    seguidor = EventFollower(eventos_ruta, lambda ev: _con_evento(ev)) if eventos_ruta else None

    def _con_evento(ev: dict) -> None:
        for efecto in estado.apply(ev):
            if efecto[0] == "qbit_ok":
                append_upload_log(job_id, "info", t(QBIT_AÑADIDO), stream="system")
            elif efecto[0] == "qbit_fallo":
                append_upload_log(job_id, "error", mensaje_qbit_fallo(efecto[1], reenvio=True, nombre=nombre,
                                                                         ruta=efecto[2]), stream="system")

    def _con_linea(linea: str) -> None:
        # Con eventos el texto solo se registra (ver _run_uploadrr_subprocess_body).
        if estado is not None and estado.start is None:
            seguidor.read()
        if estado is None or estado.start is None:
            _avisar_de_qbit(job_id, linea, secrets)

    try:
        if os.path.isdir(cwd):
            if not cmd.get("config"):
                raise sin_config_por_subida(cwd)
            prepare_tracker_files(cwd, cmd.get("tracker_files"))
            preparar_config_de_la_subida(job_id, cwd, cmd["config"], solo_cliente=True)
        args = cmd["args"]
        if eventos_ruta and not prepare_file(eventos_ruta):
            # Sin fichero limpio, por texto; Uploadrr no escribe en la ruta rechazada y no se borra después.
            estado = seguidor = eventos_ruta = None
            args = without_events(args)
            append_upload_log(job_id, "warning", t("No se puede preparar el fichero de eventos de Uploadrr; "
                                                   "el resultado se decide por su texto."), stream="system")
        proc = _lanzar_uploadrr(job_id, [cmd["executable"]] + args, cwd)
        codigo, sin_tiempo, _out, _err = _leer_y_esperar(
            job_id, proc, _TIMEOUT, secrets, _con_linea, seguidor=seguidor)
    finally:
        _soltar_proceso(job_id, proc)
        borrar_config_de_la_subida(cmd.get("config"))
        delete_tracker_files(cmd.get("tracker_files"))
        delete_file(eventos_ruta)
    if sin_tiempo:
        return FALLIDO, t("Reenvío a qBittorrent fallido: no terminó en {seconds} s. El torrent puede haberse quedado "
                          "parado en qBittorrent.", seconds=_TIMEOUT)
    if estado is not None and estado.start is not None:
        r = estado.result
        if r is not None and r["ok"] and codigo == 0:
            return OK, t("Reenvío a qBittorrent hecho: qBittorrent ha comprobado los ficheros y lo siembra.")
        if r is None or r["ok"]:
            if r is None:
                return FALLIDO, t("Reenvío a qBittorrent fallido (exit code {code}): Uploadrr murió sin dar un "
                                  "resultado. La subida a {tracker} sigue igual.", code=codigo, tracker=nombre)
            return FALLIDO, t("Reenvío a qBittorrent fallido (exit code {code}): Uploadrr dijo que fue bien pero salió "
                              "con error. La subida a {tracker} sigue igual.", code=codigo, tracker=nombre)
        return FALLIDO, t("Reenvío a qBittorrent fallido: {reason}. La subida a {tracker} sigue igual.",
                          reason=failure_message(r, nombre, destino.uploadrr), tracker=nombre)
    if codigo != 0:
        return FALLIDO, t("Reenvío a qBittorrent fallido (exit code {code}). La subida a {tracker} sigue igual.",
                          code=codigo, tracker=nombre)
    return OK, t("Reenvío a qBittorrent hecho: qBittorrent ha comprobado los ficheros y lo siembra.")


def _reenviar(job_id: int, torrent_id: str, cmd: dict, secrets: list[str], destino=EMU) -> None:
    empezada = time.monotonic()
    try:
        resultado, final = _lanzar(job_id, torrent_id, cmd, secrets, destino)
    except Exception as exc:
        resultado = FALLIDO
        final = t("Reenvío a qBittorrent fallido: {error}", error=redact_secrets(texto_de_error(exc), secrets))
    try:
        append_upload_log(job_id, "info" if resultado == OK else "error", final, stream="system")
        if resultado == OK:
            mark_phase_done(job_id, "qbittorrent_add")
    except Exception:
        logger.exception("Reenvío %s: no se pudo guardar el resultado (%s)", job_id, resultado)
    guardado = _write_final_state(job_id, resultado)
    # After the state is saved: an end line means the app recorded the result, not only that Uploadrr said so.
    log_event(logger, "qbit_resend", "end" if resultado == OK and guardado else "fail", "Reenvío a qBittorrent",
              job=job_id, torrent=torrent_id, resultado=resultado, guardado=guardado,
              durationMs=duration_ms(empezada), error=None if resultado == OK else final)
    if resultado == OK:
        try:
            seeding_qbit.olvidar_cache()
        except Exception:
            logger.exception("Reenvío %s: no se pudo olvidar la caché de qBittorrent", job_id)


def _write_final_state(job_id: int, resultado: str) -> bool:
    """Writes the resend's final state, retried when the DB is busy: a row left 'en_curso' blocks deleting it and makes
    new uploads of the same content wait for it until the next restart. True once saved."""
    for intento in range(1, _STATE_WRITE_ATTEMPTS + 1):
        try:
            _escribir_estado(job_id, resultado)
            return True
        except Exception:
            if intento == _STATE_WRITE_ATTEMPTS:
                logger.error("Reenvío %s: no se pudo guardar el estado (%s) tras %d intentos; queda en curso hasta "
                             "reiniciar", job_id, resultado, intento, exc_info=True)
                return False
            logger.warning("Reenvío %s: no se pudo guardar el estado (%s), intento %d", job_id, resultado, intento,
                           exc_info=True)
            time.sleep(_STATE_WRITE_PAUSE * intento)

"""Ejecución del subproceso de Uploadrr y arranque de una subida."""
from __future__ import annotations

import json
import logging
import os
import signal
import subprocess
import threading
import time
from contextlib import closing
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import quote

from ... import __version__
from ...database import get_setting_canonical
from ...i18n import t
from ...integrations.emu_limitador import directorio_compartido
from ...integrations.qbittorrent import qbit_configurado
from ..upload_states import TERMINAL_STATUSES
from ..upload_steps import read_substeps, substep_from_line
from ..upload_result_parser import build_error_summary, classify_upload_result
from ..uploadrr_contract import RUNTIME_EMU, render_command_preview
from ..uploadrr_events import (
    EventState,
    EventFollower,
    delete_file,
    classify_with_events,
    for_tracker,
    state_record,
    prepare_file,
    without_events,
)
from ..uploadrr_progress import parse_uploadrr_progress
from ..structured_log import duration_ms, log_event
from . import capturas_alojadas, procesos
from .comun import (
    CONFIRMATION_TOKEN,
    ETAPA_ESPERANDO_TURNO,
    QBIT_AÑADIDO,
    QBIT_LOGIN_INCORRECTO,
    QBIT_SIN_TORRENT_FIRMADO,
    QBIT_YA_ESTABA,
    _collect_secrets,
    _get_db_conn,
    _now,
    logger,
    mensaje_incierto,
    mensaje_qbit_fallo,
    redact_secrets,
    subida_completada,
)
from .concurrencia import _upload_concurrency_gate
from .config import (
    ConfigNoPreparada,
    borrar_config_de_la_subida,
    delete_tracker_files,
    preparar_config_de_la_subida,
    preparar_descripcion_de_la_subida,
    prepare_tracker_files,
    sin_config_por_subida,
)
from .consultas import (
    build_uploadrr_execution_command,
    get_upload_job,
    tracker_del_trabajo,
    validate_upload_job_start,
    with_current_base_sources,
)
from .salida import Salida, lineas
from .estado import (
    _avanzar_job,
    _check_trailer_and_log,
    _esta_cancelado,
    _finalize_job_status,
    _notify_upload_completed,
    _notify_upload_failed,
)
from .procesos import (
    _PROCESOS,
    _PROCESOS_LOCK,
    _UPLOAD_HANDOFFS,
    _detener_proceso,
    _senalar_grupo,
    _terminar_y_esperar,
)
from .progreso import advance_running_phase, mark_phase_done, mark_phase_failed
from .registro import _ficha_del_torrent, append_upload_log, create_upload_artifact, marcar_torrent_subido
from ...integrations.base import texto_de_error


# Margen a las tuberías tras salir Uploadrr (segundos).
_GRACIA_LECTORES = 15
_REAP_GRACE_S = 5
# Name of each upload's execution thread, plus its job id: lets the tests wait for its cleanup to end.
UPLOAD_THREAD_PREFIX = "upload-job-"


def _run_uploadrr_subprocess(job_id: int, cmd: dict, secrets: list[str], *, pre_gated: bool = False) -> None:
    """Execute Uploadrr in a background thread. Updates job status, logs, and result artifacts.

    pre_gated=True means the caller (the queued-job pipeline, upload_queue.py's
    _run_queued_job) already holds this job's concurrency slot from before its
    own preprocessing (verificación pre-subida/nomenclatura/remux) — so this
    function must NOT acquire again (that would double-count the same job
    against the limit), only release once the real work here is done. Every
    other entry point (CLI, direct retry, the legacy direct-start endpoint)
    calls this on an already-"ready" job with no preprocessing to gate, so it
    still acquires here itself, right at the actual heavy work, same as before.
    """
    if not pre_gated and not _upload_concurrency_gate.acquire(
            job_id, cancelada=lambda: _esta_cancelado(job_id)):
        append_upload_log(job_id, "info", t("Subida cancelada mientras esperaba turno; no se lanza."), stream="system")
        log_event(logger, "upload", "end", "Subida cancelada mientras esperaba turno", job=job_id, resultado="cancelled")
        return
    try:
        _run_uploadrr_subprocess_body(job_id, cmd, secrets)
    finally:
        _upload_concurrency_gate.release()


def _finish_upload_handoff(job_id: int) -> None:
    with _PROCESOS_LOCK:
        _UPLOAD_HANDOFFS.discard(job_id)
    from ..upload_queue import wake_upload_dispatcher
    wake_upload_dispatcher()


def _run_handed_off_upload(job_id: int, cmd: dict, secrets: list[str]) -> None:
    try:
        _run_uploadrr_subprocess(job_id, cmd, secrets, pre_gated=True)
    finally:
        _finish_upload_handoff(job_id)


def _estado_para_el_log(job_id: int) -> str:
    """The job's status for a log line; never raises."""
    try:
        return (get_upload_job(job_id) or {}).get("status") or "?"
    except Exception:
        return "?"


def _log_failure(job_id: int, message: str) -> None:
    """The log line of a job already saved as failed: one that can't be written must not cost it its notice."""
    try:
        append_upload_log(job_id, "error", message, stream="system")
    except Exception:
        logger.exception("Subida %s: no se pudo registrar el final de la subida", job_id)


def _intake_ready(job: dict, cmd: dict, log=None) -> bool:
    """Check again after the thread handoff and just before spawning Uploadrr."""
    from ..intake_folder import approval_error, approval_valid
    if not job:
        return False
    if job.get("intake_approval") == "manual":
        return True
    with closing(_get_db_conn()) as conn:
        if (job.get("prepared_path") and job["prepared_path"] == cmd.get("source_path")
                and approval_valid(conn, job, prepared=job["prepared_path"])):
            return True
    message = approval_error()
    if _finalize_job_status(job["id"], "failed", stage="failed", error_message=message, finished_at=_now()):
        _log_failure(job["id"], message)
        _notify_upload_failed(job["id"], message)
        if log:
            log("fail", "Subida fallida", job=job["id"], tracker=job.get("tracker"), error=message)
    return False


def _record_qbit_phase(job_id: int, progress_state: dict, hay_qbit: bool, nombre: str) -> None:
    """After the tracker accepted the upload: the tracker phase done and how the qBittorrent add went."""
    mark_phase_done(job_id, "uploading_emu")
    # Safety net: if qBittorrent isn't configured in Uploadrr, it
    # never prints anything for this step (not even to stderr) and
    # "qbittorrent_add" would otherwise stay stuck "pending" forever
    # on an otherwise-successful job — mark it done here regardless
    # of whether the real add_to_client() output was actually seen.
    # But NOT if we actually saw it fail (bad qBittorrent login) —
    # that's a real, detected failure, not silence, and force-marking
    # it "done" would hide it behind a fully green Fases table.
    # Y si falló se guarda como fallida: si no, se quedaba «En curso» con la duración contando.
    if progress_state.get("qbittorrent_add_failed"):
        mark_phase_failed(job_id, "qbittorrent_add")
    elif hay_qbit and not progress_state["qbittorrent_added"]:
        # Con qBittorrent configurado y sin `Added to:` no se añadió nada: sigue disponible «Reenviar».
        mark_phase_failed(job_id, "qbittorrent_add")
        append_upload_log(
            job_id, "error",
            t("qBittorrent: Uploadrr terminó sin confirmar que el torrent se añadiera. Revisa qBittorrent. "
              "{done}", done=subida_completada(nombre)),
            stream="system",
        )
    else:
        mark_phase_done(job_id, "qbittorrent_add")


def _record_qbit_phase_safe(job_id: int, progress_state: dict, hay_qbit: bool, nombre: str) -> None:
    """_record_qbit_phase after the job's outcome is written: a failure there is logged and changes nothing else.
    Tried twice (it can be repeated): «Reenviar» is offered by the failed phase it records."""
    for _ in range(2):
        try:
            return _record_qbit_phase(job_id, progress_state, hay_qbit, nombre)
        except Exception:
            logger.exception("Subida %s: no se pudo apuntar la fase de qBittorrent", job_id)


def _ya_completada(job_id: int) -> bool:
    """Whether the row already has `completed` committed. False when it can't be read."""
    try:
        with closing(_get_db_conn()) as conn:
            fila = conn.execute("SELECT status FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
        return bool(fila) and fila["status"] == "completed"
    except Exception:
        logger.exception("Subida %s: no se pudo leer su estado", job_id)
        return False


def _guardar_completada(job_id: int, campos: dict) -> bool:
    """Write `completed` (False: cancelled meanwhile). Retried once (a conditional UPDATE, safe to repeat): a database
    locked past its busy timeout once would otherwise leave the tracker's acceptance to the unexpected-exception
    handler. A write that raised after its commit still counts: the completion side (qBittorrent phase, notice) goes
    on instead of the failure path."""
    for intento in (1, 2):
        try:
            return _finalize_job_status(job_id, "completed", **campos)
        except Exception:
            if _ya_completada(job_id):
                logger.exception("Subida %s: guardada como completada, pero falló un paso posterior", job_id)
                return True
            if intento == 2:
                raise
            logger.exception("Subida %s: no se pudo guardar como completada; se reintenta", job_id)
    return False  # unreachable


def _run_uploadrr_subprocess_body(job_id: int, cmd: dict, secrets: list[str]) -> None:
    executable = cmd["executable"]
    args = cmd["args"]
    cwd = cmd.get("cwd") or "."

    # Build safe_command_json without secrets
    safe_preview = redact_secrets(cmd.get("command_preview", ""), secrets)
    safe_cmd_json = json.dumps({
        "executable": "[python]",
        "args_preview": safe_preview,
        "cwd": cwd,
        "using_prepared_path": cmd.get("using_prepared_path"),
        "source_path": cmd.get("source_path"),
    }, ensure_ascii=False)

    started_dt = datetime.now(timezone.utc)
    started_at = started_dt.isoformat()
    empezada = time.monotonic()
    registro = {"cerrado": False}

    def _log_upload(phase, message, **fields) -> None:
        """The run's one end or fail line; without one (a cancel), the `finally` below writes it. Only the first
        counts: a step after the end line that fails doesn't add a fail line to an upload that worked."""
        if registro["cerrado"]:
            return
        registro["cerrado"] = True
        log_event(logger, "upload", phase, message, **fields)
    timeout = cmd.get("timeout") or None

    # Todo dentro del try: un fallo en cualquier paso (la base bloqueada al
    # escribir el primer estado, p. ej.) termina el job como fallido y borra
    # el config de la subida, en vez de dejarlo «en marcha» para siempre.
    proc: subprocess.Popen | None = None
    accepted: dict = {}  # the torrent's record once the tracker accepted it, kept if `completed` can't be saved
    eventos_ruta = cmd.get("eventos")
    config_ruta = cmd.get("config")
    tracker_files = cmd.get("tracker_files")
    descripcion_ruta = cmd.get("descripcion")
    try:
        # El tracker de la subida: sus mensajes lo nombran a él, no a eMuwarez.
        job = get_upload_job(job_id) or {}
        if not _intake_ready(job, cmd, _log_upload):
            return
        destino = tracker_del_trabajo(job)

        def _cancelado() -> None:
            append_upload_log(job_id, "info", t("Subida cancelada antes de lanzar Uploadrr; no se lanza."), stream="system")

        # Cancelar puede llegar en cualquier momento: cada escritura de estado
        # lo respeta, y si ya está cancelado no se lanza nada.
        if not _avanzar_job(
            job_id,
            "running",
            stage="running",
            started_at=started_at,
            safe_command_json=safe_cmd_json,
            last_log_at=_now(),
        ):
            _cancelado()
            return
        append_upload_log(job_id, "info", t("Iniciando proceso Uploadrr…"), stream="system")
        append_upload_log(
            job_id,
            "info",
            f"Comando: {safe_preview}",
            stream="system",
        )
        if cmd.get("subir_igualmente"):
            append_upload_log(job_id, "warning", t("Sin buscar duplicados en {tracker} (-sdc): lo pidió el usuario "
                                                   "con «Subir igualmente».", tracker=destino.nombre), stream="system")

        # Save prepared file artifact if applicable
        if cmd.get("using_prepared_path") and cmd.get("source_path"):
            create_upload_artifact(
                job_id, "prepared_file",
                name="archivo preparado",
                path=cmd["source_path"],
            )

        # Phase 10F: las claves de Ajustes van al config de esta subida (--config); el finally lo borra (éxito, fallo,
        # timeout o cancelación). Un Uploadrr que no lo admite no se lanza.
        if cmd.get("runtime_type") == RUNTIME_EMU and os.path.isdir(cwd):
            if not _avanzar_job(job_id, "running", stage="config_staging"):
                _cancelado()
                return
            if not config_ruta:
                raise sin_config_por_subida(cwd)
            prepare_tracker_files(cwd, tracker_files)
            preparar_config_de_la_subida(job_id, cwd, config_ruta)
            with closing(_get_db_conn()) as conn:
                current_args, refused = with_current_base_sources(args, job, conn, cwd)
            if refused:
                raise ConfigNoPreparada(refused)
            if current_args != args:
                args = current_args
                preview = redact_secrets(render_command_preview([executable] + args), secrets)
                append_upload_log(job_id, "info", f"Comando: {preview}", stream="system")
        if descripcion_ruta:
            preparar_descripcion_de_la_subida(descripcion_ruta, cmd["descripcion_texto"])
        if not _avanzar_job(job_id, "running", stage="running"):
            _cancelado()
            return

        if eventos_ruta and not prepare_file(eventos_ruta):
            eventos_ruta = None  # ni se sigue ni se lee: podría quedar el de un intento anterior
            args = without_events(args)  # ni Uploadrr escribe en la ruta rechazada
            append_upload_log(job_id, "warning", t("No se puede preparar el fichero de eventos de Uploadrr; "
                                                   "el resultado se decide por su texto."), stream="system")
        huellas_al_lanzar = None
        if cmd.get("runtime_type") == RUNTIME_EMU:
            try:
                huellas_al_lanzar = capturas_alojadas.huellas(cmd["source_path"])
                if aviso := capturas_alojadas.sembrar(job, cwd):
                    append_upload_log(job_id, "info", aviso, stream="system")
            except capturas_alojadas.CapturasSinQuitar:
                raise  # their broken links would be published: the job fails and its retry tries again
            except Exception:  # sin ellas Uploadrr las rehace: no frena la subida
                logger.exception("Subida %s: no se pudieron reutilizar las capturas alojadas", job_id)
        if not _intake_ready(job, cmd, _log_upload):
            return
        proc = _lanzar_uploadrr(job_id, [executable] + args, cwd)

        if not _avanzar_job(job_id, "running", process_id=proc.pid):
            # Cancelar llegó entre medias y no vio el proceso: se detiene aquí.
            append_upload_log(job_id, "info", t("Subida cancelada al arrancar; se detiene Uploadrr."), stream="system")
            _detener_proceso(proc)
        append_upload_log(job_id, "info", f"PID: {proc.pid}", stream="system")

        progress_lock = threading.Lock()
        progress_state = {"phase": None, "pct": 0, "last_sig": None, "qbittorrent_add_failed": False,
                          "qbittorrent_added": False}

        def _track_uploadrr_progress(line: str) -> None:
            parsed = parse_uploadrr_progress(line)
            if not parsed:
                return
            phase_key, pct, ok_state = parsed
            with progress_lock:
                if phase_key == progress_state["phase"] and pct < progress_state["pct"] and ok_state is not False:
                    pct = progress_state["pct"]
                sig = (phase_key, pct, ok_state)
                if sig == progress_state["last_sig"]:
                    return
                progress_state["phase"] = phase_key
                progress_state["pct"] = pct
                progress_state["last_sig"] = sig
                if phase_key == "qbittorrent_add":
                    if ok_state is False:
                        progress_state["qbittorrent_add_failed"] = True
                    elif ok_state is True:
                        progress_state["qbittorrent_add_failed"] = False
                        progress_state["qbittorrent_added"] = True
            advance_running_phase(job_id, phase_key, pct)
            # Distinct, clearly-flagged line beyond the raw stdout passthrough
            # already captured above — otherwise this only shows up as one
            # more anonymous line among hundreds in Ver Logs.
            if phase_key == "qbittorrent_add" and ok_state is True:
                append_upload_log(job_id, "info", t(QBIT_AÑADIDO), stream="system")
            elif phase_key == "qbittorrent_add" and ok_state is False:
                if "Torrent upload succeeded, but failed to" in line:
                    # UNIT3D.py's re-download-after-upload step 403'd (or
                    # otherwise failed) — no [tracker]{name}.torrent ever
                    # gets written, so add_to_client() has nothing to add.
                    # Not a qBittorrent problem at all; the eMuwarez upload
                    # itself did succeed.
                    append_upload_log(job_id, "error", for_tracker(t(QBIT_SIN_TORRENT_FIRMADO), destino.nombre),
                                      stream="system")
                elif "Torrent client add failed:" in line:
                    motivo = redact_secrets(line.split("Torrent client add failed:", 1)[1].strip(), secrets)
                    append_upload_log(
                        job_id, "error",
                        t("qBittorrent: falló al añadir o etiquetar el torrent ({reason}). Revisa qBittorrent. {done}",
                          reason=motivo, done=subida_completada(destino.nombre)),
                        stream="system",
                    )
                else:
                    append_upload_log(job_id, "error", t(QBIT_LOGIN_INCORRECTO), stream="system")

        # Un trabajo que reanuda parte de los pasos que dejó hechos el anterior (queue: _paso_preparar).
        subpasos_hechos: list[str] = read_substeps((get_upload_job(job_id) or {}).get("pasos_uploadrr_json"))

        def _apuntar_clave(clave: str | None) -> None:
            """Apunta en el trabajo cada paso que Uploadrr dice haber terminado: un reintento que reanuda sabe
            así qué no tiene que repetir."""
            with progress_lock:
                if clave is None or clave in subpasos_hechos:
                    return
                subpasos_hechos.append(clave)
                crudo = json.dumps(subpasos_hechos)
            _avanzar_job(job_id, "running", pasos_uploadrr_json=crudo)

        def _apuntar_subpaso(line: str) -> None:
            """El paso que la línea (`Step done:`, `Torrent URL:`) da por terminado."""
            _apuntar_clave(substep_from_line(line))

        estado_ev = EventState() if eventos_ruta else None
        seguidor = EventFollower(eventos_ruta, lambda ev: _procesar_evento(ev)) if eventos_ruta else None

        def _hacer(efecto: tuple) -> None:
            """Escribe lo que dice un evento (ver EventState.apply)."""
            tipo = efecto[0]
            if tipo == "fase":
                advance_running_phase(job_id, efecto[1], efecto[2])
            elif tipo == "paso":
                _apuntar_clave(efecto[1])
                if efecto[1] == "tracker":
                    marcar_torrent_subido(job_id, estado_ev.url, estado_ev.torrent_id)
            elif tipo == "qbit_ok":
                with progress_lock:
                    progress_state["qbittorrent_add_failed"] = False
                    progress_state["qbittorrent_added"] = True
                if efecto[1]:
                    append_upload_log(job_id, "info", t(QBIT_YA_ESTABA), stream="system")
                append_upload_log(job_id, "info", t(QBIT_AÑADIDO), stream="system")
            elif tipo == "qbit_fallo":
                with progress_lock:
                    progress_state["qbittorrent_add_failed"] = True
                append_upload_log(job_id, "error", mensaje_qbit_fallo(efecto[1], nombre=destino.nombre, ruta=efecto[2]),
                                  stream="system")
            elif tipo == "envio":
                # También si ya se canceló: Cancelar espera a que se borre (ciclo_de_vida._esperar_respuesta_del_tracker).
                from ..upload_states import escribir_estado
                escribir_estado(job_id, salvo=(), post_iniciado_at=_now() if efecto[1] else None)

        def _procesar_evento(ev: dict) -> None:
            for efecto in estado_ev.apply(ev):
                try:
                    _hacer(efecto)
                except Exception:
                    logger.exception("Subida %s: no se pudo aplicar el evento %s de Uploadrr", job_id, ev.get("ev"))

        def _procesar_linea(line: str) -> None:
            # Con eventos mandan ellos y el texto solo se registra; hasta que llega `inicio` (o si nunca llega: una
            # versión sin eventos, un fichero que no se puede escribir) el texto decide como siempre.
            if estado_ev is not None:
                if estado_ev.start is None:
                    seguidor.read()  # the event may already be written but not yet read by the follower
                if estado_ev.start is not None:
                    return
            try:
                # La línea sin redactar: un secreto que coincida con una palabra de las marcas las rompería.
                # Lo que se registra de ella se redacta allí.
                _track_uploadrr_progress(line)
            except Exception:
                logger.exception("Subida %s: no se pudo actualizar el progreso", job_id)
            try:
                _apuntar_subpaso(line)
                if ficha := _ficha_del_torrent(redact_secrets(line, secrets)):
                    marcar_torrent_subido(job_id, ficha["result_url"], ficha["result_torrent_id"])
            except Exception:
                logger.exception("Subida %s: no se pudo apuntar el paso que terminó Uploadrr", job_id)

        returncode, timed_out, stdout_lines, stderr_lines = _leer_y_esperar(
            job_id, proc, timeout, secrets, _procesar_linea, seguidor=seguidor)
        por_eventos = estado_ev is not None and estado_ev.start is not None
        # También tras un fallo o un timeout: las que llegaron a alojarse valen para la próxima.
        if cmd.get("runtime_type") == RUNTIME_EMU:
            try:
                capturas_alojadas.guardar(job_id, cwd, cmd["source_path"], huellas_al_lanzar)
            except Exception:  # sin ellas, la próxima subida del fichero las rehace: no cambia esta
                logger.exception("Subida %s: no se pudieron apuntar sus capturas", job_id)

        def _ficha(texto: str) -> dict:
            """La ficha del torrent subido: la de `subido`; la impresa si no hay eventos, o si se cortaron a medias
            (sin `resultado`, o con uno bueno sin `subido`). Un `resultado` fallido sin `subido` manda sobre el texto."""
            if not por_eventos:
                return _ficha_del_torrent(texto)
            if estado_ev.url or (estado_ev.result is not None and not estado_ev.result.get("ok")):
                return state_record(estado_ev)
            return _ficha_del_torrent(texto)

        # Murió (o lo pararon) a mitad del envío al tracker y sin ficha: no se sabe si entró.
        incierta = por_eventos and estado_ev.sending and not estado_ev.url

        if timed_out:
            finished_dt = datetime.now(timezone.utc)
            finished_at = finished_dt.isoformat()
            duration_seconds = int((finished_dt - started_dt).total_seconds())
            msg = t("Proceso cancelado por timeout ({seconds}s).", seconds=timeout)
            if incierta:
                msg += " " + mensaje_incierto(destino.nombre)
            subido = _ficha("\n".join(stdout_lines))
            if _finalize_job_status(
                job_id, "failed",
                stage="timeout",
                exit_code=returncode,
                finished_at=finished_at,
                duration_seconds=duration_seconds,
                error_message=msg,
                **subido,
                last_log_at=_now(),
                last_error_at=finished_at,
            ):
                _log_failure(job_id, msg)
                _log_upload("fail", "Subida fallida por timeout", job=job_id,
                            tracker=job.get("tracker"), durationMs=duration_ms(empezada), timeout=timeout)
                _notify_upload_failed(job_id, msg, result_url=subido.get("result_url"))
            return

        finished_dt = datetime.now(timezone.utc)
        finished_at = finished_dt.isoformat()
        duration_seconds = int((finished_dt - started_dt).total_seconds())

        stdout_text = "\n".join(stdout_lines)
        stderr_text = "\n".join(stderr_lines)

        # The outcome first, from what Uploadrr said and without touching the database: a write below that fails
        # (a locked database) must not turn an upload the tracker accepted into a generic failure.
        if por_eventos:
            result = classify_with_events(estado_ev, returncode, destino.nombre, destino.uploadrr)
            if (estado_ev.result or {}).get("codigo") == "rechazado" and result["status"] == "failed":
                # El motivo del rechazo (lo que dijo el tracker) solo está en el texto, y los frenos del lote lo leen.
                result["error_summary"] = (build_error_summary(stderr_text, stdout_text, returncode)
                                           or result["error_summary"])
            if not result["result_url"]:
                ficha = _ficha(stdout_text)
                result["result_url"], result["torrent_id"] = ficha.get("result_url"), ficha.get("result_torrent_id")
        else:
            result = classify_upload_result(stdout_text, stderr_text, returncode)

        # Whether qBittorrent is configured, read on its own: unknown (the settings could not be read) counts as
        # configured, so a torrent nothing confirmed was added leaves the phase failed and «Reenviar» available.
        try:
            with closing(_get_db_conn()) as conn:
                hay_qbit = qbit_configurado(
                    get_setting_canonical(conn, "qbit.url"), get_setting_canonical(conn, "qbit.qui_proxy_url"),
                )
        except Exception:
            logger.exception("Subida %s: no se pudo leer si qBittorrent está configurado", job_id)
            hay_qbit = True
        # Transient progress marker only, applied atomically and only while
        # still "running" — must never clobber a "cancelled" status that
        # cancel_upload_job() may have set concurrently while this process
        # was still exiting after SIGTERM. Best-effort: the outcome is already decided.
        try:
            with closing(_get_db_conn()) as conn:
                conn.execute(
                    "UPDATE upload_jobs SET stage = 'finalizing', updated_at = ? WHERE id = ? AND status = 'running'",
                    (_now(), job_id),
                )
                conn.commit()
        except Exception:
            logger.exception("Subida %s: no se pudo apuntar la fase final", job_id)

        if result["status"] == "completed":
            accepted = {"torrent_subido": 1, **{k: v for k, v in (
                ("result_url", result["result_url"]), ("result_torrent_id", result["torrent_id"])) if v}}
            # La ficha del torrent: la línea `Torrent URL:` de Uploadrr, no la primera URL que imprima.
            # Informative copies (the row keeps result_url and result_torrent_id): one that can't be written doesn't
            # change an upload already made.
            try:
                if result["result_url"]:
                    create_upload_artifact(job_id, "uploaded_url", name="URL subida", url=result["result_url"])
                if result["torrent_id"]:
                    create_upload_artifact(job_id, "torrent_id", name="torrent_id", value=result["torrent_id"])
            except Exception:
                logger.exception("Subida %s: no se pudo guardar la ficha del torrent como artefacto", job_id)

            campos_completada = dict(
                stage="finished",
                exit_code=0,
                finished_at=finished_at,
                duration_seconds=duration_seconds,
                result_url=result["result_url"],
                result_torrent_id=result["torrent_id"],
                last_log_at=_now(),
                last_success_at=finished_at,
            )
            completada = _guardar_completada(job_id, campos_completada)
            if not completada:
                # Cancelled by the user: neither «completed» nor its notice, but its torrent did reach the tracker and
                # the qBittorrent step still says whether «Reenviar a qBittorrent» is needed.
                _record_qbit_phase_safe(job_id, progress_state, hay_qbit, destino.nombre)
                return
            # From here on the job is completed: what follows is bookkeeping, and none of it may fail the upload.
            _record_qbit_phase_safe(job_id, progress_state, hay_qbit, destino.nombre)
            try:
                append_upload_log(
                    job_id, "info",
                    t("Proceso finalizado correctamente (exit code 0). Duración: {seconds}s", seconds=duration_seconds),
                    stream="system",
                )
            except Exception:
                logger.exception("Subida %s: no se pudo registrar el final de la subida", job_id)
            _log_upload("end", "Subida completada", job=job_id, tracker=job.get("tracker"),
                        durationMs=duration_ms(empezada), url=result["result_url"] or None)
            _check_trailer_and_log(job_id)
            avisos = [a for a in (result["season_pack_warning"], *result["tracker_warnings"]) if a]
            for aviso in avisos:
                # Un aviso que no se puede registrar no cambia una subida ya hecha.
                try:
                    append_upload_log(job_id, "warning", aviso, stream="system")
                except Exception:
                    logger.exception("Subida %s: no se pudo registrar un aviso de Uploadrr", job_id)
            _notify_upload_completed(job_id, result["result_url"], aviso=" ".join(avisos) or None)
        else:
            safe_err = redact_secrets(result["error_summary"] or f"exit code {returncode}", secrets)
            if incierta:
                safe_err += f"\n{mensaje_incierto(destino.nombre)}"  # detrás: el freno del lote lee la primera línea
            # Si el torrent llegó a subirse antes de fallar, su ficha sigue siendo útil y su enlace no se borra.
            subido = _ficha(stdout_text)

            if not _finalize_job_status(
                job_id, "failed",
                stage="failed",
                exit_code=returncode,
                finished_at=finished_at,
                duration_seconds=duration_seconds,
                error_message=safe_err[:2000],
                **subido,
                # Con qué torrents del tracker chocó, si fue un duplicado (solo lo dicen los eventos).
                duplicados_json=(json.dumps(result["duplicados"], ensure_ascii=False)
                                 if result.get("duplicados") is not None else None),
                last_log_at=_now(),
                last_error_at=finished_at,
            ):
                return  # cancelada por el usuario: ni «fallida» ni aviso
            _log_failure(job_id, t("Proceso fallido (exit code {code}). Duración: {seconds}s", code=returncode,
                                   seconds=duration_seconds))
            _log_upload("fail", "Subida fallida", job=job_id, tracker=job.get("tracker"),
                        exit=returncode, durationMs=duration_ms(empezada), error=safe_err)
            _notify_upload_failed(job_id, safe_err, result_url=subido.get("result_url"))

    except FileNotFoundError as exc:
        finished_at = _now()
        msg = t("Ejecutable no encontrado: {error}", error=texto_de_error(exc))
        # First, so a DB that fails below can't leave the run without its fail line.
        _log_upload("fail", "Subida fallida", level=logging.ERROR, job=job_id,
                    durationMs=duration_ms(empezada), error=msg)
        if _finalize_job_status(
            job_id, "failed",
            salvo=tuple(TERMINAL_STATUSES),
            stage="failed",
            finished_at=finished_at,
            error_message=msg[:2000],
            last_error_at=finished_at,
        ):  # one cancelled or already finished keeps its outcome, with no failure in its log or the notices
            _log_failure(job_id, msg)
            _notify_upload_failed(job_id, msg)
    except Exception as exc:
        finished_at = _now()
        msg = redact_secrets(texto_de_error(exc), secrets)
        _log_upload("fail", "Subida fallida: excepción inesperada", level=logging.ERROR, job=job_id,
                    durationMs=duration_ms(empezada), error=msg)
        if _finalize_job_status(
            job_id, "failed",
            # Only from a status that is not final yet: a step that fails after the job completed (or failed) must
            # not overwrite its outcome, and a job cancelled meanwhile stays cancelled.
            salvo=tuple(TERMINAL_STATUSES),
            stage="failed",
            finished_at=finished_at,
            error_message=msg[:2000],
            last_error_at=finished_at,
            **accepted,
        ):  # a job cancelled meanwhile stays cancelled, with no failure in its log or the notices
            _log_failure(job_id, msg if isinstance(exc, ConfigNoPreparada)
                         else t("Excepción inesperada: {error}", error=msg))
            _notify_upload_failed(job_id, msg, result_url=accepted.get("result_url"))
    finally:
        _soltar_proceso(job_id, proc)
        borrar_config_de_la_subida(config_ruta)
        delete_tracker_files(tracker_files)
        delete_file(descripcion_ruta)
        delete_file(eventos_ruta)
        if not registro["cerrado"]:
            # Cancelled before launch or while running: the start line still gets its end (after the cleanup).
            log_event(logger, "upload", "end", "Subida terminada sin resultado", job=job_id,
                      resultado=_estado_para_el_log(job_id), durationMs=duration_ms(empezada))


def _lanzar_uploadrr(job_id: int, argv: list[str], cwd: str) -> subprocess.Popen:
    """Lanza Uploadrr en su propia sesión y lo apunta en _PROCESOS (la subida y el reenvío a qBittorrent)."""
    env = {k: v for k, v in os.environ.items()}
    # Uploadrr cuenta sus peticiones a eMuwarez en el mismo fichero que la app (src/utils/limitador.py).
    env["LIMITADOR_DIR"] = str(directorio_compartido())
    env["EMUWARR_VERSION"] = __version__  # su User-Agent con eMuwarez, el mismo que el de la app

    # Sesión propia: Cancelar y el timeout señalan el grupo entero (Uploadrr,
    # mkbrr, ffmpeg…) y no solo el PID de Python.
    # Lanzar y apuntar, bajo el candado con que se apaga el servidor: una vez
    # empezado el apagado no se lanza otro, y ninguno se escapa de la lista.
    with _PROCESOS_LOCK:
        # La bandera vive en procesos (la pone detener_procesos_en_marcha): se lee por el módulo, no por copia.
        if procesos._apagando:
            raise RuntimeError(t("El servidor se está apagando; no se lanza Uploadrr."))
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            text=True,
            errors="replace",
            cwd=cwd if os.path.isdir(cwd) else None,
            env=env,
            start_new_session=True,
        )
        _PROCESOS[job_id] = proc
    return proc


def _cerrar_sin_lanzar(conn) -> None:
    """Close a reader's connection, if any, without raising. Returns None so the caller can drop its reference."""
    if conn is not None:
        try:
            conn.close()
        except Exception:
            logger.debug("No se pudo cerrar la conexión del lector", exc_info=True)
    return None


def _leer_y_esperar(
    job_id: int,
    proc: subprocess.Popen,
    timeout: int | None,
    secrets: list[str],
    procesar: Callable[[str], None],
    seguidor: EventFollower | None = None,
) -> tuple[int, bool, list[str], list[str]]:
    """Registra en el job cada línea redactada, pasa la cruda a `procesar` (que no debe lanzar) y espera a que salga.
    Con `seguidor`, mientras tanto va leyendo el fichero de eventos, y al salir hace su última lectura.
    Devuelve (código de salida, si se pasó del timeout, líneas de stdout, líneas de stderr), sin las del medio si hubo
    demasiadas (salida.py)."""
    stdout, stderr = Salida(), Salida()

    def _read_stream(stream, level, stream_name, salida):
        # One connection per reader thread for the whole job, each line still committed on its own: opening (with
        # init_db) and closing one per line cost a WAL checkpoint, with its fsyncs, whenever it was the last one open.
        conn = None
        try:
            for line, cortada in lineas(stream):
                safe_line = redact_secrets(line, secrets)
                if cortada:  # it may end in the first part of a secret, as it is or quoted (longer)
                    safe_line = safe_line[:-max((len(quote(s, safe="")) for s in secrets), default=0) or None]
                registrar = salida.guardar(safe_line)
                # Si guardar la línea falla (base bloqueada, disco lleno) se
                # sigue leyendo: sin nadie vaciando la tubería, Uploadrr se
                # queda bloqueado escribiendo hasta el timeout.
                try:
                    if registrar:
                        if conn is None:
                            conn = _get_db_conn()
                        append_upload_log(job_id, level, safe_line, stream=stream_name, conn=conn)
                except Exception:
                    logger.exception("Subida %s: no se pudo registrar una línea de %s", job_id, stream_name)
                    # The next line starts on a fresh connection, without whatever this one left half done.
                    conn = _cerrar_sin_lanzar(conn)
                procesar(line)
        finally:
            _cerrar_sin_lanzar(conn)

    t_out = threading.Thread(
        target=_read_stream,
        args=(proc.stdout, "info", "stdout", stdout),
        daemon=True,
    )
    t_err = threading.Thread(
        target=_read_stream,
        args=(proc.stderr, "warning", "stderr", stderr),
        daemon=True,
    )
    t_out.start()
    t_err.start()
    parar_eventos = threading.Event()
    t_eventos = None
    if seguidor is not None:
        t_eventos = threading.Thread(target=seguidor.follow, args=(parar_eventos,), daemon=True)
        t_eventos.start()
    # El resultado lo decide el código de salida, no el fin de las tuberías:
    # un hijo de Uploadrr (mkbrr, ffmpeg…) que las herede las mantiene
    # abiertas aunque Uploadrr ya haya salido, y esperarlas daba por fallida
    # una subida buena tras el timeout.
    timed_out = False
    try:
        try:
            returncode = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            returncode = _terminar_y_esperar(proc)
    except BaseException:
        parar_eventos.set()  # el hilo del seguidor no se queda sondeando para siempre
        raise
    limite = time.monotonic() + _GRACIA_LECTORES
    for lector in (t_out, t_err):
        lector.join(timeout=max(0, limite - time.monotonic()))
    if t_out.is_alive() or t_err.is_alive():
        _senalar_grupo(proc, signal.SIGKILL)  # lo que quede vivo en el grupo
        t_out.join(timeout=5)
        t_err.join(timeout=5)
    if seguidor is not None:
        parar_eventos.set()
        t_eventos.join(timeout=5)
        seguidor.finish()
    for salida, level, stream_name in ((stdout, "info", "stdout"), (stderr, "warning", "stderr")):
        _registrar_las_ultimas(job_id, salida, level, stream_name)
    return returncode, timed_out, stdout.todas(), stderr.todas()


def _registrar_las_ultimas(job_id: int, salida: Salida, level: str, stream_name: str) -> None:
    """The end of an output too long to be logged whole as it came. Never raises: the upload is already decided."""
    omitidas, ultimas = salida.ultimas()
    if not ultimas:
        return
    try:
        with closing(_get_db_conn()) as conn:
            if omitidas:
                append_upload_log(job_id, "warning", t("Salida demasiado larga: se omiten {n} líneas.", n=omitidas),
                                  stream="system", conn=conn)
            for linea in ultimas:
                append_upload_log(job_id, level, linea, stream=stream_name, conn=conn)
    except Exception:
        logger.exception("Subida %s: no se pudo registrar el final de %s", job_id, stream_name)


def _forget_process(job_id: int, proc: subprocess.Popen) -> None:
    with _PROCESOS_LOCK:
        if _PROCESOS.get(job_id) is not proc:
            return  # a late cleanup must not unregister a replacement
        del _PROCESOS[job_id]
        procesos._UNOBSERVED.pop(job_id, None)
    from ..upload_queue import wake_upload_dispatcher
    wake_upload_dispatcher()


def _reap_process(job_id: int, proc: subprocess.Popen) -> None:
    try:
        proc.wait()
    except Exception:
        logger.exception("Subida %s: no se pudo confirmar la salida; conserva la reserva del contenido", job_id)
        procesos._mark_unobserved(job_id, proc)
    else:
        _forget_process(job_id, proc)


def _soltar_proceso(job_id: int, proc: subprocess.Popen | None) -> None:
    """Termina el hijo sin bloquear la plaza si tarda en salir."""
    if proc is None:
        return
    if proc.poll() is None and _senalar_grupo(proc, signal.SIGKILL):
        try:
            proc.wait(timeout=_REAP_GRACE_S)
        except subprocess.TimeoutExpired:
            pass
        else:
            _forget_process(job_id, proc)
            return
    if proc.poll() is not None:
        _forget_process(job_id, proc)
        return
    # Keep only this content claimed. A stuck child must not keep the upload slot or delay unrelated work.
    logger.warning("Subida %s: el proceso sigue activo tras la limpieza; se espera en segundo plano", job_id)
    try:
        threading.Thread(target=_reap_process, args=(job_id, proc), name=f"upload-reap-{job_id}", daemon=True).start()
    except Exception:
        logger.exception("Subida %s: no se pudo iniciar la espera; conserva la reserva del contenido", job_id)
        procesos._mark_unobserved(job_id, proc)


def start_upload_job(
    job_id: int,
    *,
    dry_run: bool = True,
    start: bool = False,
    confirmation: str | None = None,
    conn=None,
    pre_gated: bool = False,
    wait: bool = False,
) -> dict:
    """Start or preview a job.

    pre_gated=True: the caller already holds this job's concurrency slot
    (see _run_uploadrr_subprocess) — passed through unchanged to the spawned
    thread, not acted on here.

    wait=True: no volver hasta que la subida termine (las pruebas).

    - dry_run=True (default): validate and return command preview, do not execute.
    - dry_run=False, start=True, confirmation=INICIAR_UPLOADRR: execute real Uploadrr.
    - Any other combination: blocked.
    """
    own = conn is None
    conn = conn or _get_db_conn()
    try:
        validation = validate_upload_job_start(job_id, conn=conn)
        job = validation.get("job")

        if dry_run:
            cmd = build_uploadrr_execution_command(job, conn=conn) if job else {}
            return {
                "job_id": job_id,
                "action": "dry_run",
                "status": job.get("status", "unknown") if job else "not_found",
                "stage": job.get("stage") if job else None,
                "dry_run": True,
                "valid": validation["valid"],
                "errors": validation["errors"],
                "warnings": validation["warnings"],
                "command_preview": cmd.get("command_preview"),
                "using_prepared_path": cmd.get("using_prepared_path"),
                "message": t("Dry-run: no se ha ejecutado Uploadrr."),
                "error": None,
            }

        if not start:
            return {
                "job_id": job_id,
                "action": "blocked",
                "status": "blocked",
                "stage": None,
                "dry_run": False,
                "errors": [t("Se requiere start=true para iniciar la ejecución.")],
                "warnings": [],
                "command_preview": None,
                "message": None,
                "error": "blocked",
            }

        if confirmation != CONFIRMATION_TOKEN:
            return {
                "job_id": job_id,
                "action": "blocked",
                "status": "blocked",
                "stage": None,
                "dry_run": False,
                "errors": [t('Se requiere confirmación exacta: "{token}".', token=CONFIRMATION_TOKEN)],
                "warnings": [],
                "command_preview": None,
                "message": None,
                "error": "confirmation_required",
            }

        if not validation["valid"]:
            return {
                "job_id": job_id,
                "action": "blocked",
                "status": "blocked",
                "stage": None,
                "dry_run": False,
                "errors": validation["errors"],
                "warnings": validation["warnings"],
                "command_preview": None,
                "message": None,
                "error": "validation_failed",
            }

        cmd = build_uploadrr_execution_command(job, conn=conn)
        secrets = _collect_secrets(conn)

        # Build the response before the thread takes ownership of a pre-acquired slot.
        response = {
            "job_id": job_id,
            "action": "started",
            "status": "running",
            "stage": "running",
            "dry_run": False,
            "errors": [],
            "warnings": validation.get("warnings", []),
            "command_preview": redact_secrets(cmd.get("command_preview", ""), secrets),
            "using_prepared_path": cmd.get("using_prepared_path"),
            "message": t("Uploadrr ha terminado.") if wait
            else t("Uploadrr iniciado en background. Consulta los logs para el progreso."),
            "error": None,
        }

        from ..upload_states import escribir_estado

        # Direct starts and prepared handoffs take the same durable claim. A
        # handoff already owns a concurrency slot, not the right to start this
        # particular row; the direct caller can run in a different process.
        tomada = False
        etapa_antes = "preflight"
        for _ in range(3):
            fila = conn.execute("SELECT status, stage FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
            if fila is None or fila["status"] != "ready" or fila["stage"] == ETAPA_ESPERANDO_TURNO:
                break
            tomada = conn.execute(
                "UPDATE upload_jobs SET stage = ?, updated_at = ? WHERE id = ? AND status = 'ready' AND stage IS ?",
                (ETAPA_ESPERANDO_TURNO, _now(), job_id, fila["stage"])).rowcount > 0
            if tomada:
                etapa_antes = fila["stage"] or "preflight"
                break
        conn.commit()
        if not tomada:
            mensaje = t("La subida #{job_id} ya está esperando plaza.", job_id=job_id)
            return {
                "job_id": job_id,
                "action": "blocked",
                "status": "blocked",
                "stage": None,
                "dry_run": False,
                "errors": [mensaje],
                "warnings": [],
                "command_preview": None,
                "message": mensaje,
                "error": "ya_en_espera",
            }

        def devolver_turno() -> None:
            escribir_estado(job_id, desde={"ready"}, desde_etapa=ETAPA_ESPERANDO_TURNO,
                            stage=etapa_antes, conn=conn)

        registered = False
        try:
            # Notify through the state writer, without undoing a cancellation.
            escribir_estado(job_id, desde={"ready"}, desde_etapa=ETAPA_ESPERANDO_TURNO,
                            stage=ETAPA_ESPERANDO_TURNO, conn=conn)
            if not pre_gated:
                # The durable claim already keeps new resends off these files.
                from ..upload_queue import resend_running_for_content

                reenvio = resend_running_for_content(conn, job_id)
                if reenvio is not None:
                    devolver_turno()
                    mensaje = t("La subida #{job_id} del mismo contenido se está reenviando a qBittorrent; "
                                "empieza cuando termine.", job_id=reenvio["id"])
                    return {
                        "job_id": job_id,
                        "action": "blocked",
                        "status": "blocked",
                        "stage": None,
                        "dry_run": False,
                        "errors": [mensaje],
                        "warnings": [],
                        "command_preview": None,
                        "message": mensaje,
                        "error": "reenvio_en_curso",
                    }
            hilo = threading.Thread(
                target=_run_handed_off_upload if pre_gated else _run_uploadrr_subprocess,
                args=(job_id, cmd, secrets),
                name=f"{UPLOAD_THREAD_PREFIX}{job_id}",
                daemon=True,
            )
            # Before the thread starts, so its end or fail line can't come first.
            log_event(logger, "upload", "start", "Subida iniciada", job=job_id, tracker=(job or {}).get("tracker"),
                      titulo=(job or {}).get("title") or (job or {}).get("torrent_name") or "?")
            if pre_gated:
                # The preparation worker may finish before the execution thread's first instruction.
                with _PROCESOS_LOCK:
                    _UPLOAD_HANDOFFS.add(job_id)
                    registered = True
            hilo.start()
        except Exception as exc:
            if registered:
                _finish_upload_handoff(job_id)
            devolver_turno()
            log_event(logger, "upload", "fail", "Subida: no se pudo arrancar el hilo", level=logging.ERROR,
                      job=job_id, error=texto_de_error(exc))
            raise

        if wait:
            try:
                hilo.join()
            except KeyboardInterrupt:
                # Uploadrr tiene su propia sesión y ya no recibe el Ctrl-C del terminal.
                with _PROCESOS_LOCK:
                    proc = _PROCESOS.get(job_id)
                if proc is not None:
                    _detener_proceso(proc)
                raise
            final = get_upload_job(job_id, conn=conn) or response
            response.update(status=final.get("status"), stage=final.get("stage"))

        return response
    finally:
        if own:
            conn.close()

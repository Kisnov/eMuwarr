"""Queued upload orchestration.

Clicking "Subir a eMuwarez" no longer runs rename/remux/preflight/start
synchronously in the browser request — it creates an upload_jobs row in
status='queued' and returns immediately, so the UI can jump straight to
Subidas and watch it. A bounded dispatcher starts preparation for queued work;
the existing concurrency gate still limits preparation and Uploadrr together.

SAFETY CONTRACT: same as nomenclature.py / mkv_remux.py / upload_execution.py
— every real filesystem/subprocess step still goes through their own
confirmation-token-gated apply functions; this module only orchestrates them
in sequence and records progress/failure on the job row. El archivo de la
biblioteca nunca cambia de nombre, y no se escribe en él si lo comparte otro
enlace (ver _preparar_fichero).
"""
from __future__ import annotations

import functools
import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable
from contextlib import ExitStack, suppress
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .. import i18n
from ..database import connect, row_to_dict, rows_to_dicts
from ..integrations.base import texto_de_error
from .structured_log import duration_ms, log_event

logger = logging.getLogger("emuwarez.upload")

# A job in any of these statuses is still "alive" for its library item — a
# new "Subir"/automático click must not create an unrelated second job while
# one of these is in flight, it has to wait or be told to view the existing
# one instead.
from .ajustes_registro import AJUSTES as _AJUSTES
from .upload_steps import (REUSABLE_SUBSTEPS, read_substeps, resume_from, substeps_it_would_reuse,
                           uploadrr_can_resume)
from .upload_states import (ACTIVE_JOB_STATUSES, PREPARATORY_STATUSES, asignacion_etapa_parada,  # noqa: E402
                            escribir_estado)
from .events import EVENT_UPLOAD_STATUS, publish
from . import trackers
from .full_disc import disc_folder_root
from .upload_folder import CouldNotPrepare
from .filesystem_safety import VIDEO_EXTENSIONS

# Remux overrides the user edited in the wizard's "Ver Pistas" card are
# persisted on the job row itself (remux_overrides_json): a later retry has
# to be able to read them back.
_LOCK = threading.Lock()
# Trabajos cuyo hilo de preparación sigue vivo. Cancelar en 'preparing' solo
# marca la fila: el hilo termina el paso en curso (renombrar, remuxear) y
# hasta entonces no se puede lanzar otro sobre el mismo fichero.
_EN_CURSO: set[int] = set()

# Waiting jobs are durable in SQLite. This process only keeps their IDs, not
# a thread or Future for each one, and only dispatches submissions it owns.
_MAX_QUEUE_WORKERS = 16
_DISPATCH_LOCK = threading.Lock()
_DISPATCH_WAKE = threading.Event()
_PENDING: set[int] = set()
_DISPATCHER: threading.Thread | None = None
_DISPATCH_STOP: threading.Event | None = None
# One legacy source waiter for blockers owned by another process, separate from preparation capacity.
_SHARED_WAITER_STOP: threading.Event | None = None
_DISPATCH_OPEN = True



def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_queue_positions() -> dict[int, tuple[int, int]]:
    """Rank the registered gate waiters first, then runnable pending jobs by ID.
    Work still waiting for its source has no slot rank yet.
    """
    from .upload_execution import _upload_concurrency_gate
    with _DISPATCH_LOCK:
        # A dispatcher admission cannot remove an ID between the two snapshots.
        pending = sorted(_PENDING)
        gate = _upload_concurrency_gate.posiciones()
    if not pending:
        return gate
    conn = connect()
    try:
        # A wait for the same source has no honest slot number yet. This also filters
        # cancellations made from another process, even with no free workers.
        runnable, _, _ = _dispatch_plan(conn, pending, len(pending))
    finally:
        conn.close()
    ordered = [*sorted(gate, key=gate.get), *(jid for jid in runnable if jid not in gate)]
    return {jid: (i, len(ordered)) for i, jid in enumerate(ordered, 1)}


def _find_latest_job_for_item(conn, item_id: int, tracker: str = trackers.POR_DEFECTO) -> dict | None:
    """The tip of this item's retry chain: the job nobody else's
    retry_of_job_id points at. Every "Subir" click chains onto
    this instead of creating an unrelated row, so the item's full upload
    activity (including past Completado attempts) stays in one place.

    Una cadena por tracker: la subida a N.O.B.S de un elemento no reintenta la de eMuwarez.

    A preparatory row (PREPARATORY_STATUSES: a 'ready' row nothing started) that retries
    nothing is skipped as a tip: the interface hides it, so a new upload chained onto it hung from a row nobody sees.
    One that retries an attempt stays the tip, and its parent is not: the parent is already retried, and
    _insert_and_start_queued_job refuses a second retry of it (a live one must keep blocking; a forked chain would
    have two tips). (The batch's own tip rule, consultas.CONDICION_PUNTA, keeps them all: there a 'ready' attempt is
    still running.)"""
    preparatorios = sorted(PREPARATORY_STATUSES)
    row = conn.execute(
        "SELECT * FROM upload_jobs WHERE library_item_id = ? AND tracker = ? "
        f"AND (retry_of_job_id IS NOT NULL OR status NOT IN ({','.join('?' * len(preparatorios))})) "
        "AND id NOT IN (SELECT retry_of_job_id FROM upload_jobs "
        "WHERE retry_of_job_id IS NOT NULL) ORDER BY id DESC LIMIT 1",
        (item_id, tracker, *preparatorios),
    ).fetchone()
    return row_to_dict(row)


def _aviso_incierta(latest: dict | None, tracker: str) -> str | None:
    """El aviso si `latest`, la última subida del elemento a `tracker`, quedó incierta: puede estar ya en el tracker.
    Also when its torrent already reached the tracker though it failed or was cancelled afterwards."""
    from .upload_execution.comun import mensaje_incierto, mensaje_ya_subido, resultado_incierto, torrent_ya_subido
    if latest and resultado_incierto(latest):
        return mensaje_incierto(trackers.obtener(tracker).nombre, volver_a_subir=True)
    # Its torrent is already on the tracker even though the upload did not finish: uploading again would duplicate it.
    if latest and torrent_ya_subido(latest):
        return mensaje_ya_subido(latest, trackers.obtener(tracker).nombre, volver_a_subir=True)
    return None


def _motivo_reintento_ahora(previa: dict, incierta_confirmada: bool) -> str | None:
    """queue_retry_for_job's refusal, against the row read inside the insert's transaction."""
    from .upload_execution.comun import mensaje_incierto, mensaje_ya_subido, resultado_incierto, torrent_ya_subido
    from .upload_execution.consultas import tracker_del_trabajo
    if torrent_ya_subido(previa):
        return mensaje_ya_subido(previa, tracker_del_trabajo(previa).nombre)
    if resultado_incierto(previa) and not incierta_confirmada:
        return mensaje_incierto(tracker_del_trabajo(previa).nombre)
    return None


def _marcas_ya_subido(latest: dict | None) -> dict:
    """For an "incierta" answer: whether that last upload's torrent IS on the tracker (`ya_subido`, not a cut-off
    send that may or may not have arrived) and whether «Reenviar a qBittorrent» can seed it; the dialog says which."""
    from .upload_execution.comun import torrent_ya_subido
    if not (latest and torrent_ya_subido(latest)):
        return {}
    from .upload_execution.reenvio_qbit import reenvio_posible
    return {"ya_subido": True, "puede_reenviar_qbit": reenvio_posible(latest)}


def _condicion_activa() -> tuple[str, tuple]:
    """La condición SQL de un trabajo vivo: en un estado activo o con un dueño local."""
    vivos = sorted(_local_content_owners())
    return (f"(status IN ({','.join('?' * len(ACTIVE_JOB_STATUSES))}) "
            f"OR id IN ({','.join('?' * len(vivos))}))", (*ACTIVE_JOB_STATUSES, *vivos))


def trabajo_activo(conn, item_id: int, tracker: str | None = None) -> dict | None:
    """El trabajo en marcha de este elemento, si hay alguno. Cuenta también
    uno cancelado cuyo hilo aún no ha terminado. Con `tracker`, solo el de ese tracker."""
    condicion, parametros = _condicion_activa()
    filtro, extra = (" AND tracker = ?", (tracker,)) if tracker else ("", ())
    return row_to_dict(conn.execute(
        f"SELECT * FROM upload_jobs WHERE library_item_id = ?{filtro} AND {condicion} ORDER BY id DESC LIMIT 1",
        (item_id, *extra, *parametros),
    ).fetchone())


# Cada cuánto mira una subida si ya terminó la del mismo contenido a otro tracker (_esperar_a_la_anterior).
ESPERA_ENTRE_TRACKERS_S = 3.0


def _local_content_owners() -> set[int]:
    """Workers or supervised children that can still touch the prepared files."""
    return _content_owner_snapshot()[0]


def _content_owner_snapshot() -> tuple[set[int], set[int]]:
    from .upload_execution.procesos import _content_process_owners

    with _LOCK:
        prep = set(_EN_CURSO)
    owned, unobserved = _content_process_owners()
    return prep | owned, unobserved


def _anterior_en_curso(conn, job_id: int) -> dict | None:
    """La subida del mismo contenido, creada antes que esta, que sigue viva (normalmente la de otro tracker).

    Las dos comparten el fichero de la carpeta de subidas y el `tmp/<nombre>` de Uploadrr (capturas, BASE.torrent):
    a la vez se pisarían. Por eso una espera a la otra; la más antigua va primero.
    A running resend to qBittorrent of any upload of the same content counts too: it launches Uploadrr with
    `--resume` on the same `tmp/<name>`."""
    # The owner counts even while the job is 'ready' or a cancellation has been committed but cleanup is not done.
    vivos = sorted(_local_content_owners())
    return row_to_dict(conn.execute(
        "SELECT o.* FROM upload_jobs o JOIN upload_jobs j ON j.id = ? "
        "WHERE o.id != j.id AND ((j.library_item_id IS NOT NULL AND o.library_item_id = j.library_item_id) "
        "OR (j.prepared_path IS NOT NULL AND o.prepared_path = j.prepared_path)) AND ("
        f"(o.id < j.id AND (o.status IN ({','.join('?' * len(ACTIVE_JOB_STATUSES))}) "
        f"OR o.id IN ({','.join('?' * len(vivos))}))) OR o.reenvio_qbit_estado = 'en_curso') "
        "ORDER BY o.id LIMIT 1",
        (job_id, *ACTIVE_JOB_STATUSES, *vivos),
    ).fetchone())


def _busy_predicate(outer: str, live: list[int] | None = None) -> tuple[str, tuple]:
    """SQL condition on alias `o`: another upload of the same content as row `outer` that is live or being resent to
    qBittorrent. Same content means the same library item or, for rows that lost theirs, the same prepared file.
    Live means an active status, a direct start waiting for its slot ('ready' at the queued stage) or a pipeline
    thread still running. They all share the uploads-folder file and Uploadrr's `tmp/<name>`."""
    from .upload_execution.comun import ETAPA_ESPERANDO_TURNO
    if live is None:
        live = sorted(_local_content_owners())
    sql = (f"o.id != {outer}.id "
           f"AND (({outer}.library_item_id IS NOT NULL AND o.library_item_id = {outer}.library_item_id) "
           f"OR ({outer}.prepared_path IS NOT NULL AND o.prepared_path = {outer}.prepared_path)) "
           f"AND (o.status IN ({','.join('?' * len(ACTIVE_JOB_STATUSES))}) "
           f"OR (o.status = 'ready' AND o.stage = ?) OR o.id IN ({','.join('?' * len(live))}) "
           "OR o.reenvio_qbit_estado = 'en_curso')")
    return sql, (*ACTIVE_JOB_STATUSES, ETAPA_ESPERANDO_TURNO, *live)


def other_live_job_for_content(conn, job_id: int) -> dict | None:
    """For «Reenviar a qBittorrent» and retries: the first other upload of the same content that is live or being
    resent (see `_busy_predicate`), or None."""
    sql, params = _busy_predicate("j")
    return row_to_dict(conn.execute(
        f"SELECT o.* FROM upload_jobs o JOIN upload_jobs j ON j.id = ? WHERE {sql} ORDER BY o.id LIMIT 1",
        (job_id, *params),
    ).fetchone())


def resend_running_for_content(conn, job_id: int) -> dict | None:
    """A resend to qBittorrent in progress of this upload or another of the same content (library item or, without
    one, prepared file), or None."""
    return row_to_dict(conn.execute(
        "SELECT o.* FROM upload_jobs o JOIN upload_jobs j ON j.id = ? "
        "WHERE o.reenvio_qbit_estado = 'en_curso' AND (o.id = j.id "
        "OR (j.library_item_id IS NOT NULL AND o.library_item_id = j.library_item_id) "
        "OR (j.prepared_path IS NOT NULL AND o.prepared_path = j.prepared_path)) ORDER BY o.id LIMIT 1",
        (job_id,),
    ).fetchone())


def content_busy_sql(outer: str = "upload_jobs") -> tuple[str, tuple]:
    """`NOT EXISTS` guard for an UPDATE that claims row `outer` for a resend: checking and claiming in one statement,
    so two resends (or a resend and a new upload) of the same content can't both pass the check."""
    owners = sorted(_local_content_owners())
    sql, params = _busy_predicate(outer, owners)
    return (f"{outer}.id NOT IN ({','.join('?' * len(owners))}) "
            f"AND NOT EXISTS (SELECT 1 FROM upload_jobs o WHERE {sql})", (*owners, *params))


def _esperar_a_la_anterior(job_id: int, *, watcher_stop: threading.Event | None = None) -> bool:
    """Espera, sin ocupar plaza de «Subidas en paralelo», a que acabe la subida anterior del mismo contenido.
    Devuelve False si a esta la cancelaron (o ya no está en cola) mientras esperaba."""
    from .upload_execution import append_upload_log
    avisada = False
    while watcher_stop is None or not watcher_stop.is_set():
        conn = connect()
        try:
            fila = conn.execute("SELECT status FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
            if not fila or fila["status"] != "queued":
                return False
            anterior = _anterior_en_curso(conn, job_id)
            if anterior is None:
                return True
            if not avisada and watcher_stop is None:
                nombre = trackers.obtener(anterior.get("tracker") or trackers.POR_DEFECTO).nombre
                append_upload_log(job_id, "info", i18n.t("Espera a que termine la subida #{job_id} ({tracker}): las dos "
                                                         "usan el mismo fichero preparado.", job_id=anterior["id"],
                                                         tracker=nombre), stream="system", conn=conn)
                avisada = True
        finally:
            conn.close()
        if watcher_stop is None:
            time.sleep(ESPERA_ENTRE_TRACKERS_S)
        elif not watcher_stop.wait(ESPERA_ENTRE_TRACKERS_S):
            # One legacy waiter also advances jobs whose different external predecessor finished first.
            wake_upload_dispatcher()
    return False


# What external_uploads._adopt_row may rewrite on a source nothing copies yet: a copy is written only if these are
# still what «Subir también a…» checked.
_COPY_SOURCE_STATE = ("library_item_id", "prepared_path", "adoptada_qbit_hash", "huellas_preparacion_json")


def _insert_and_start_queued_job(
    conn, item: dict, *,
    request_item_id: int | None = None,
    request_title: str | None = None,
    request_url: str | None = None,
    retry_of_job_id: int | None = None,
    retry_count: int = 0,
    remux_overrides: dict | None = None,
    remux_snapshot: dict | None = None,
    checks: dict | None = None,
    nomenclature_proposal_id: int | None = None,
    nomenclature_snapshot: dict | None = None,
    season_overrides: dict | None = None,
    reutiliza_preparacion: bool = False,
    lote_id: str | None = None,
    anonimo: bool | None = None,
    personal_release: bool | None = None,
    tracker: str = trackers.POR_DEFECTO,
    copia_de_job_id: int | None = None,
    copia_de_estado: tuple | None = None,
    descripcion: str | None = None,
    personal_signature: bool = False,
    subir_igualmente: bool = False,
    comprobar_incierta: bool = False,
    reintento_confirmado: bool | None = None,
    avisar_si_ya_subido: bool = False,
    trailer: str | None = None,
    intake_approval: str = "manual",
    written: list | None = None,
) -> dict:
    """Shared by queue_upload_for_item() and queue_retry_for_job(): insert a
    fresh 'queued' row for `item` and start its pipeline right away.

    `checks` — the pre-upload checks result ({"checks": [...], "ready": bool})
    already computed by the manual wizard before the user confirmed, persisted
    verbatim as checks_snapshot_json so the job detail page can show exactly
    what the user saw and approved, without re-running anything.

    `nomenclature_proposal_id`/`nomenclature_snapshot` — for a manual upload,
    the exact nomenclature_proposals row the user confirmed in the wizard
    (looked up by the caller, queue_upload_for_item()): the id pins
    _run_queued_job()'s apply_nomenclature_proposal() call to THIS proposal
    instead of "whichever is latest", and the snapshot is written immediately
    so the job detail page doesn't show "Pendiente" until the pipeline
    actually reaches the nomenclature step. Left None for an automatic
    (staging-pipeline) job — that absence is what queue_retry_for_job() uses
    to tell manual from automatic jobs apart when carrying values forward.

    `remux_overrides`/`remux_snapshot` — same idea for the per-track manual
    edits (renamed persisted column, replacing the old in-memory
    _PENDING_REMUX_OVERRIDES dict) and the wizard's already-merged
    (base plan + edits) track table.

    `season_overrides` — {"source": ..., "provider": ..., "tag": ...} edited
    by hand in the wizard's now-editable season Source/Proveedor/Tag fields
    (None for a single movie/episode). _run_queued_job() reads this back and
    forwards it to season_pack.apply_season_pack() so the choice actually
    reaches the real renamed files, not just the staging preview.

    `reutiliza_preparacion` — un reintento que reanuda: _run_queued_job() reutiliza los
    ficheros que dejó preparados la subida anterior si siguen valiendo (ver
    _motivo_no_reutilizable).

    `request_title`/`request_url` — la petición que cubre la subida, copiada
    tal cual estaba al encolar (ver _foto_de_la_peticion).

    `lote_id` — la etiqueta del lote o tanda a la que pertenece (ver services/batches.py); None si es suelta.

    `anonimo`/`personal_release` — lo elegido a mano en el Resumen del asistente; None deja que lo decidan los
    grupos de Configuración cuando el trabajo quede listo (_marcar_lista).

    `tracker` — el id del tracker (services/trackers.py) al que va: un trabajo por tracker. Uno en marcha del mismo
    contenido a OTRO tracker no lo impide: este espera a que acabe (_esperar_a_la_anterior) y reutiliza su preparación.

    `copia_de_job_id` — «Subir también a…» (services/also_upload.py): la subida completada a otro tracker cuyo fichero
    y torrent reutiliza esta. Con él, la preparación no rehace nada: o es el mismo fichero, o falla (_paso_preparar).

    `descripcion` — la descripción propia (BBCode) escrita en el Resumen; Uploadrr la añade a la que genera.

    `trailer` — the YouTube id pasted in the Resumen; Uploadrr uses it instead of TMDb's (`--youtube`).

    `subir_igualmente` — «Subir igualmente» (queue_retry_for_job): Uploadrr no busca duplicados (`-sdc`).

    `comprobar_incierta` — si `retry_of_job_id` quedó incierto, no se crea y devuelve `status` "incierta"
    (queue_upload_for_item). Se mira dentro de la transacción: pudo acabar así después de leerlo.

    `reintento_confirmado` — queue_retry_for_job's own refusal, checked again here against the row as it is now: its
    worker may have recorded the tracker's acceptance (or a send cut off) after the caller read it. Not None means
    refuse a retry whose torrent reached the tracker, and one left uncertain unless this is True.

    `avisar_si_ya_subido` — the user confirmed `retry_of_job_id` as an uncertain send: if its torrent is now known to be
    on the tracker (its worker recorded it after the warning), that is warned about instead of queued.
    """
    motivo = trackers.motivo_para_no_subir(conn, tracker)
    if motivo:
        return {"status": "blocked", "errors": [motivo], "job": None}
    from .mkv_remux import fijar_pistas
    remux_overrides = fijar_pistas(remux_overrides, (remux_snapshot or {}).get("ordered_tracks"))
    if tracker != trackers.POR_DEFECTO or copia_de_job_id or item.get("item_type") != "season":
        # Las normas del tracker (services/tracker_rules.py), antes de crear nada: lo que no admite no llega a lanzarse.
        # The checks the browser sends may be another tracker's (the first one ticked). Only eMuwarez's own pack is left
        # to its plan, which is made again with its rules before launching.
        from .tracker_rules import rules_for_upload
        del_pack = season_overrides or {}
        # A retry checks the proposal it pins, which _paso_nombre will apply.
        fijada = nomenclature_snapshot if nomenclature_proposal_id else None
        fuente = _copy_source(conn, copia_de_job_id)
        fijada = copied_name(conn, fuente, item, tracker) or fijada
        rules_item, read_file = item, True
        if copia_de_job_id and item.get("item_type") != "season":
            # A copy uploads its source's prepared file: its languages, as the offer (also_upload._rule_input) and
            # the launch (_populate_ready) judge them, not the library file's.
            from .media_info_service import with_prepared_file_languages
            rules_item = with_prepared_file_languages(item, fuente["prepared_path"] if fuente else None)
            read_file = False
        reglas = rules_for_upload(conn, rules_item, tracker, overrides=remux_overrides,
                                  languages=del_pack.get("idiomas"), tag=del_pack.get("tag"),
                                  source_override=del_pack.get("source"), proposal=fijada,
                                  read_file=read_file)
        if not reglas.permitido:
            return {"status": "blocked", "errors": [reglas.motivo], "job": None}
    now_iso = _now_iso()

    # Comprobar y crear en la misma transacción: con dos clics en "Reintentar"
    # o dos pestañas, las dos peticiones pasaban la comprobación antes de que
    # ninguna insertara, y el mismo contenido se subía dos veces.
    prior_isolation = conn.isolation_level
    conn.isolation_level = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        if retry_of_job_id is not None:
            # La guardia de queue_retry_for_job va fuera de esta transacción: dos reintentos a la vez del mismo
            # intento podían pasarla los dos y dejar la cadena con dos puntas.
            hijo = conn.execute("SELECT id FROM upload_jobs WHERE retry_of_job_id = ? LIMIT 1",
                                (retry_of_job_id,)).fetchone()
            if hijo:
                conn.execute("ROLLBACK")
                return {"status": "blocked", "job": None, "errors": [
                    i18n.t("Ya se reintentó (subida #{job_id}): reintenta el último intento de la cadena.",
                           job_id=hijo[0])]}
            previa = row_to_dict(conn.execute("SELECT * FROM upload_jobs WHERE id = ?", (retry_of_job_id,)).fetchone())
            if not previa:
                # Deleted since the caller read it: the new attempt would hang from a row that is gone.
                conn.execute("ROLLBACK")
                return {"status": "blocked", "job": None, "errors": [i18n.t(
                    "La subida #{job_id} cambió mientras se encolaba: vuelve a intentarlo.", job_id=retry_of_job_id)]}
            if reintento_confirmado is not None and (
                    motivo_reintento := _motivo_reintento_ahora(previa, reintento_confirmado)):
                conn.execute("ROLLBACK")
                return {"status": "blocked", "job": None, "errors": [motivo_reintento]}
            from .upload_execution.comun import torrent_ya_subido
            if (comprobar_incierta or (avisar_si_ya_subido and torrent_ya_subido(previa))) and (
                    aviso := _aviso_incierta(previa, tracker)):
                conn.execute("ROLLBACK")
                # `incierta_job_id`: the attempt the warning is about; confirming binds to it (queue_upload_for_item).
                return {"status": "incierta", "job": None, "errors": [aviso], "incierta_job_id": previa["id"],
                        **_marcas_ya_subido(previa)}
        # A copy's source can go meanwhile (an upload made outside whose own request queued nothing deletes its
        # record), or another request can adopt it again (another torrent, library item or fingerprints): checked where
        # the copy is written, so it never points at nothing nor at a source other than the one checked
        # (`copia_de_estado`: the source's _COPY_SOURCE_STATE as also_upload validated it).
        if copia_de_job_id:
            fuente_ahora = conn.execute(f"SELECT {', '.join(_COPY_SOURCE_STATE)} FROM upload_jobs WHERE id = ?",
                                        (copia_de_job_id,)).fetchone()
            if not fuente_ahora:
                conn.execute("ROLLBACK")
                return {"status": "blocked", "job": None, "errors": [i18n.t("Subida no encontrada.")]}
            if copia_de_estado is not None and tuple(fuente_ahora) != tuple(copia_de_estado):
                conn.execute("ROLLBACK")
                return {"status": "blocked", "job": None, "errors": [i18n.t(
                    "La subida #{job_id} cambió mientras se encolaba: vuelve a intentarlo.",
                    job_id=copia_de_job_id)]}
        activa = trabajo_activo(conn, item["id"], tracker)
        if activa:
            conn.execute("ROLLBACK")
            cancelada = activa.get("status") == "cancelled"
            return {
                "status": "blocked",
                "errors": [i18n.t("La subida cancelada aún está terminando el paso en curso; reintenta en un momento.")
                           if cancelada else i18n.t("Ya hay una subida en curso para este contenido.")],
                "job": activa,
            }
        cursor = conn.execute(
            """
            INSERT INTO upload_jobs (
                library_item_id, request_item_id, request_title, request_url,
                status, stage, title, path, source_path,
                retry_of_job_id, retry_count, checks_snapshot_json,
                nomenclature_proposal_id, nomenclature_snapshot_json,
                remux_overrides_json, remux_snapshot_json, season_overrides_json,
                reutiliza_preparacion, lote_id, anonimo, personal_release, tracker, copia_de_job_id, descripcion, personal_signature,
                subir_igualmente, trailer, intake_approval, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'queued', 'queued', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item["id"], request_item_id, request_title, request_url,
                item.get("title") or "Sin título",
                item.get("path") or "",
                item.get("path"),
                retry_of_job_id, retry_count,
                json.dumps(checks, ensure_ascii=False) if checks else None,
                nomenclature_proposal_id,
                json.dumps(nomenclature_snapshot, ensure_ascii=False, default=str) if nomenclature_snapshot else None,
                json.dumps(remux_overrides, ensure_ascii=False) if remux_overrides else None,
                json.dumps(remux_snapshot, ensure_ascii=False) if remux_snapshot else None,
                json.dumps(season_overrides, ensure_ascii=False) if season_overrides else None,
                1 if reutiliza_preparacion else 0,
                lote_id,
                None if anonimo is None else int(bool(anonimo)),
                None if personal_release is None else int(bool(personal_release)),
                tracker,
                copia_de_job_id,
                (descripcion or "").strip() or None,
                int(bool(personal_signature and (descripcion or "").strip())),
                int(subir_igualmente),
                (trailer or "").strip() or None,
                intake_approval,
                now_iso, now_iso,
            ),
        )
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.isolation_level = prior_isolation
    job_id = cursor.lastrowid
    if written is not None:  # the caller learns it even if something below raises (external_uploads.also_upload)
        written.append(job_id)

    # Nace un trabajo. Hay que avisar AQUÍ y no confiar en escribir_estado(),
    # que solo cubre los UPDATE: crear es un INSERT y no pasa por ella. Sin
    # esto, pulsar Subir te llevaba a la tabla de Subidas y no aparecía nada
    # hasta recargar la página, porque nadie decía que la subida existía.
    publish(EVENT_UPLOAD_STATUS, {"job_id": job_id, "status": "queued", "stage": "queued"})
    # Its request is being uploaded now: out of «Lista para subir», the Panel and the batch selection.
    from .request_readiness import refresh_after_upload
    refresh_after_upload(job_id)

    from .upload_execution import get_upload_job
    try:
        _lanzar_trabajo(job_id)
    except _DispatchClosed as exc:
        return {"status": "blocked", "job": get_upload_job(job_id, conn=conn), "errors": [texto_de_error(exc)]}
    if written is not None:  # The dispatcher took ownership, whatever the job's status says later.
        written.append(True)

    return {"status": "queued", "job": get_upload_job(job_id, conn=conn)}


def _content_keys(item_id, path):
    # Distinguish a numeric library ID from a file path; SQL NULL never matches.
    if item_id is not None:
        yield ("item", item_id)
    if path is not None:
        yield ("path", path)


def _dispatch_plan(conn, pending: list[int], free: int, *,
                   check_shared: bool = False) -> tuple[list[int], set[int], int | None]:
    # Match _anterior_en_curso, but read shared state once for the queue instead of once per candidate.
    # The worker rechecks after it is claimed. A waiting copy never needs its own waiting thread.
    live, unobserved = _content_owner_snapshot()
    states = ",".join("?" * len(ACTIVE_JOB_STATUSES))
    alive = ",".join("?" * len(live))
    first, resending = {}, {}
    for job_id, item, path, status, resend in conn.execute(
        "SELECT id, library_item_id, prepared_path, status, reenvio_qbit_estado FROM upload_jobs "
        f"WHERE status IN ({states}) OR id IN ({alive}) OR reenvio_qbit_estado = 'en_curso' ORDER BY id",
        (*ACTIVE_JOB_STATUSES, *live),
    ):
        for key in _content_keys(item, path):
            if status in ACTIVE_JOB_STATUSES or job_id in live:
                first.setdefault(key, job_id)
            if resend == "en_curso":
                resending.setdefault(key, set()).add(job_id)

    notifying = live - unobserved
    runnable, withdrawn, shared_waiter = [], set(), None
    for start in range(0, len(pending), 256):
        window = pending[start:start + 256]
        marks = ",".join("?" * len(window))
        rows = conn.execute(
            "SELECT id, library_item_id, prepared_path FROM upload_jobs "
            f"WHERE status = 'queued' AND id IN ({marks}) ORDER BY id", window,
        ).fetchall()
        withdrawn.update(set(window) - {row[0] for row in rows})
        for job_id, item, path in rows:
            blockers = set()
            for key in _content_keys(item, path):
                if (earlier := first.get(key, job_id)) < job_id:
                    blockers.add(earlier)
                blockers.update(resending.get(key, ()))
            blockers.discard(job_id)
            if blockers:
                # Local owners normally wake us. The same shared observer also covers a child
                # whose background exit waiter failed, only while a pending job needs its files.
                if check_shared and shared_waiter is None and blockers.isdisjoint(notifying):
                    shared_waiter = job_id
            else:
                runnable.append(job_id)
                if len(runnable) >= free:
                    return runnable, withdrawn, None  # local workers will occupy the available slots
    return runnable, withdrawn, shared_waiter


def wake_upload_dispatcher() -> None:
    """Wake after a local change that may free an upload or its preparation slot."""
    _DISPATCH_WAKE.set()


def _watch_shared_predecessor(job_id: int, stop: threading.Event) -> None:
    global _SHARED_WAITER_STOP
    try:
        _esperar_a_la_anterior(job_id, watcher_stop=stop)
    except Exception:
        logger.warning("No se pudo comprobar la subida anterior; se reintentará", exc_info=True)
        stop.wait(ESPERA_ENTRE_TRACKERS_S)  # a transient DB failure must not spin
    finally:
        with _DISPATCH_LOCK:
            _SHARED_WAITER_STOP = None
        wake_upload_dispatcher()


def _sync_shared_waiter(candidate: int | None) -> None:
    # Called with _DISPATCH_LOCK held. The watcher only observes SQLite; it never prepares a job.
    global _SHARED_WAITER_STOP
    if _SHARED_WAITER_STOP is not None:
        if candidate is None:
            _SHARED_WAITER_STOP.set()
        return
    if candidate is None:
        return
    stop = threading.Event()
    _SHARED_WAITER_STOP = stop
    try:
        threading.Thread(target=_watch_shared_predecessor, args=(candidate, stop),
                         name="upload-shared-waiter", daemon=True).start()
    except Exception:
        _SHARED_WAITER_STOP = None
        raise


def _dispatch(stop: threading.Event) -> None:
    global _DISPATCHER, _DISPATCH_STOP
    try:
        while True:
            with _DISPATCH_LOCK:
                if stop.is_set() or not _PENDING:
                    if _DISPATCH_STOP is stop:
                        _sync_shared_waiter(None)
                        _DISPATCHER = _DISPATCH_STOP = None
                    return
                # A wake during planning survives. A stopped dispatcher cannot clear a new lifecycle's event.
                _DISPATCH_WAKE.clear()
                pending = sorted(_PENDING)
            with _LOCK:
                free = _MAX_QUEUE_WORKERS - len(_EN_CURSO)
            retry = False
            if free > 0:
                try:
                    conn = connect()
                    try:
                        pick, withdrawn, shared_waiter = _dispatch_plan(conn, pending, free, check_shared=True)
                    finally:
                        conn.close()
                    with _DISPATCH_LOCK:
                        if stop.is_set():
                            return
                        _PENDING.difference_update(withdrawn)
                        for job_id in pick:
                            if stop.is_set():
                                return
                            if job_id not in _PENDING:
                                continue
                            with _LOCK:
                                _EN_CURSO.add(job_id)
                            try:
                                threading.Thread(target=_correr_trabajo, args=(job_id,),
                                                 name=f"subida-{job_id}", daemon=True).start()
                            except Exception:
                                with _LOCK:
                                    _EN_CURSO.discard(job_id)
                                # The DB row and its turn remain queued for when capacity returns.
                                logger.warning("No se pudo iniciar un trabajador de subidas; los trabajos pendientes siguen en cola",
                                               exc_info=True)
                                retry = True
                                break
                            _PENDING.remove(job_id)
                        if not _PENDING:
                            continue  # exit or process new work without waiting for a worker to finish
                        _sync_shared_waiter(shared_waiter if shared_waiter in _PENDING else None)
                except Exception:
                    retry = True
                    logger.warning("No se pudieron iniciar las subidas pendientes; se reintentará", exc_info=True)
            else:
                with _DISPATCH_LOCK:
                    if not stop.is_set():
                        _sync_shared_waiter(None)
            # Normal dispatch is event-driven. Only a failed DB/thread attempt retries here.
            _DISPATCH_WAKE.wait(ESPERA_ENTRE_TRACKERS_S if retry else None)
    finally:
        with _DISPATCH_LOCK:
            if _DISPATCH_STOP is stop:
                _sync_shared_waiter(None)
                _DISPATCHER = _DISPATCH_STOP = None


class _DispatchClosed(Exception):
    """The committed row was not admitted to this dispatcher's lifecycle."""


def _lanzar_trabajo(job_id: int) -> None:
    # Called after the row commits. Registering an ID does not start its own worker.
    global _DISPATCHER, _DISPATCH_STOP
    try:
        with _DISPATCH_LOCK:
            if not _DISPATCH_OPEN:
                raise _DispatchClosed(i18n.t("El servidor se está apagando; no se encola la subida."))
            with _LOCK:
                if job_id in _EN_CURSO:
                    return
            _PENDING.add(job_id)
            _DISPATCH_WAKE.set()
            if _DISPATCHER is not None:
                return
            try:
                stop = threading.Event()
                thread = threading.Thread(target=_dispatch, args=(stop,), name="upload-dispatch", daemon=True)
                thread.start()
            except Exception:
                _PENDING.discard(job_id)
                raise
            _DISPATCHER, _DISPATCH_STOP = thread, stop
    except Exception as exc:
        # This call owns only the still-queued row, never one claimed by another path.
        if isinstance(exc, _DispatchClosed):
            message = texto_de_error(exc)
        elif isinstance(exc, RuntimeError):
            message = i18n.t("No se pudo arrancar la subida: el sistema no admite más hilos. Reinténtala.")
        else:
            message = i18n.t("Error inesperado: {error}", error=texto_de_error(exc))
        _fail(job_id, message, desde=("queued",))
        raise


def start_dispatching_uploads() -> None:
    # Call only after startup reconciliation; don't re-admit IDs from an old lifecycle.
    global _DISPATCH_OPEN, _DISPATCHER, _DISPATCH_STOP
    with _DISPATCH_LOCK:
        if _DISPATCH_STOP is not None and _DISPATCH_STOP.is_set():
            _DISPATCHER = _DISPATCH_STOP = None
        _DISPATCH_OPEN = True


def stop_dispatching_uploads() -> None:
    global _DISPATCH_OPEN
    # Shutdown leaves pending rows untouched; the usual boot reconciliation guards against replay.
    with _DISPATCH_LOCK:
        _DISPATCH_OPEN = False
        _sync_shared_waiter(None)
        if _DISPATCH_STOP is not None:
            _DISPATCH_STOP.set()
            _DISPATCH_WAKE.set()
        _PENDING.clear()


def _correr_trabajo(job_id: int) -> None:
    from .upload_execution import _upload_concurrency_gate
    with _LOCK:
        _EN_CURSO.add(job_id)
    try:
        _run_queued_job(job_id)
    except Exception:
        # The pipeline owns failure before hand-off; after hand-off only Uploadrr owns the row.
        logger.exception("El trabajador de la subida %s terminó inesperadamente", job_id)
    finally:
        with _LOCK:
            _upload_concurrency_gate.olvidar(job_id)
            _EN_CURSO.discard(job_id)
        wake_upload_dispatcher()


def retirar_de_la_cola(job_id: int) -> None:
    """Cancelar en «En cola»: saca la subida de la puerta de "Subidas en
    paralelo" sin esperar a que se libere plaza. Solo si su hilo está vivo;
    sin hilo no hay nadie que vaya a recoger la retirada."""
    with _DISPATCH_LOCK:
        _PENDING.discard(job_id)
        _DISPATCH_WAKE.set()
    from .upload_execution import _upload_concurrency_gate
    with _LOCK:
        if job_id in _EN_CURSO:
            _upload_concurrency_gate.retirar(job_id)


def _peticion_de_su_tracker(conn, request_item_id: int | None, tracker: str) -> int | None:
    """Una petición es de un tracker: la subida a otro no la cubre, y va sin enlazar (el asistente manda la misma a
    cada tracker elegido)."""
    if request_item_id is None:
        return None
    fila = conn.execute("SELECT tracker FROM request_items WHERE id = ?", (request_item_id,)).fetchone()
    return None if fila and (fila["tracker"] or trackers.POR_DEFECTO) != tracker else request_item_id


def _foto_de_la_peticion(conn, request_item_id: int | None) -> tuple[str | None, str | None]:
    """Título y enlace de la petición, tal como están al encolar. La fila se
    borra cuando la petición deja de estar abierta en eMuwarez: sin esta copia,
    Subidas no podría decir qué petición cubrió la subida."""
    if request_item_id is None:
        return None, None
    from .requests import get_request
    peticion = get_request(conn, request_item_id)
    return (peticion["title"], peticion["url"]) if peticion else (None, None)


def queue_upload_for_item(
    item_id: int, *,
    request_item_id: int | None = None,
    remux_overrides: dict | None = None,
    remux_snapshot: dict | None = None,
    checks: dict | None = None,
    source_override: str | None = None,
    provider_override: str | None = None,
    tag_override: str | None = None,
    title_override: str | None = None,
    idiomas_audio: dict | None = None,
    lote_id: str | None = None,
    anonimo: bool | None = None,
    personal_release: bool | None = None,
    tracker: str = trackers.POR_DEFECTO,
    descripcion: str | None = None,
    personal_signature: bool = False,
    confirmar_incierta: bool = False,
    conn=None,
    trailer: str | None = None,
    intake_approval: str = "manual",
    confirmado_job_id: int | None = None,
    confirmado_ya_subido: bool = False,
) -> dict:
    """Encola la subida de un elemento. `lote_id`: la etiqueta de la tanda o lote al que pertenece (no se hereda
    del trabajo anterior del elemento: solo el reintento de un trabajo la conserva). `tracker`: a cuál (eMuwarez si
    no se dice); para subir a varios, una llamada por tracker, cada una con su `descripcion`. Si la última subida del
    elemento a ese tracker es de resultado incierto, devuelve `status` "incierta" sin encolar, salvo con
    `confirmar_incierta`: puede que ya esté en el tracker. The confirmation counts only for the attempt the warning
    named (`confirmado_job_id`, its `incierta_job_id`): if another attempt became the latest since, it warns again; and
    one confirmed as an uncertain send whose torrent is now known to be on the tracker (`confirmado_ya_subido` False)
    warns again with that."""
    own = conn is None
    conn = conn or connect()
    try:
        row = conn.execute("SELECT * FROM library_items WHERE id = ?", (item_id,)).fetchone()
        item = row_to_dict(row)
        if not item:
            return {"status": "blocked", "errors": [i18n.t("Item no encontrado.")], "job": None}

        latest = _find_latest_job_for_item(conn, item_id, tracker)
        retry_of_job_id = latest["id"] if latest else None
        retry_count = (latest.get("retry_count") or 0) + 1 if latest else 0

        # Manual upload: pin whichever nomenclature proposal the wizard's
        # nomenclature step already saved (saveNomenclatureFields(), before
        # queueUpload() is even called) — so _run_queued_job() applies THIS
        # exact one instead of "whichever is latest", and the job detail page
        # shows it immediately instead of "Pendiente" until the pipeline runs.
        is_season = item.get("item_type") == "season"
        proposal = None
        if not is_season:
            proposal = _propuesta_vigente(item_id, conn)

        season_overrides = None
        # provider_override "" ("Sin proveedor" elegido a mano) también cuenta.
        from .mkv_remux import idiomas_por_posicion
        idiomas = idiomas_por_posicion(idiomas_audio) if is_season else {}
        if is_season and (source_override or provider_override is not None or tag_override is not None
                          or title_override or idiomas):
            season_overrides = {
                "source": source_override, "provider": provider_override,
                "tag": tag_override, "title": title_override,
            }
            if idiomas:
                # Claves en texto: el trabajo lo guarda en JSON.
                season_overrides["idiomas"] = {str(k): v for k, v in idiomas.items()}

        request_item_id = _peticion_de_su_tracker(conn, request_item_id, tracker)
        request_title, request_url = _foto_de_la_peticion(conn, request_item_id)
        return _insert_and_start_queued_job(
            conn, item,
            request_item_id=request_item_id, request_title=request_title, request_url=request_url,
            remux_overrides=remux_overrides, remux_snapshot=remux_snapshot, checks=checks,
            nomenclature_proposal_id=proposal.get("id") if proposal else None,
            nomenclature_snapshot=proposal,
            retry_of_job_id=retry_of_job_id, retry_count=retry_count,
            season_overrides=season_overrides,
            lote_id=lote_id,
            anonimo=anonimo, personal_release=personal_release,
            tracker=tracker,
            descripcion=descripcion, personal_signature=personal_signature,
            trailer=trailer, intake_approval=intake_approval,
            comprobar_incierta=not (confirmada := confirmar_incierta and retry_of_job_id is not None
                                    and confirmado_job_id == retry_of_job_id),
            avisar_si_ya_subido=confirmada and not confirmado_ya_subido,
        )
    finally:
        if own:
            conn.close()


def queue_retry_for_job(original_job_id: int, conn=None, *, desde_el_principio: bool = False,
                        subir_igualmente: bool = False, confirmar_incierta: bool = False) -> dict:
    """Re-queue a failed/cancelled job through the same flow a fresh "Subir a
    eMuwarez" click uses — no confirmation token, since this only ever creates a brand new job row
    (the original is never touched, same as the old confirmation-gated retry).

    Si la subida original se paró con los ficheros ya preparados (upload_steps.resume_from),
    el reintento reanuda desde ahí y reutiliza la preparación; con `desde_el_principio` lo
    rehace todo. Con `subir_igualmente` («Subir igualmente», solo de una que falló por duplicado) el reintento se lanza
    sin buscar duplicados; el siguiente reintento de ese vuelve a buscarlos. Una que se cortó mientras se enviaba al
    tracker (`resultado_incierto`) solo se reintenta con `confirmar_incierta`: puede que ya esté en el tracker."""
    own = conn is None
    conn = conn or connect()
    try:
        from .upload_execution import get_upload_job
        from .upload_execution.comun import mensaje_incierto, mensaje_ya_subido, resultado_incierto, torrent_ya_subido
        from .upload_execution.consultas import tracker_del_trabajo

        original = get_upload_job(original_job_id, conn=conn)
        if not original:
            return {"status": "blocked", "errors": [i18n.t("Job original no encontrado.")], "job": None}
        if original.get("status") not in ("failed", "cancelled"):
            return {"status": "blocked", "errors": [i18n.t("Solo se puede reintentar un job fallido o cancelado.")], "job": None}
        if torrent_ya_subido(original):
            return {"status": "blocked", "job": None,
                    "errors": [mensaje_ya_subido(original, tracker_del_trabajo(original).nombre)]}
        if resultado_incierto(original) and not confirmar_incierta:
            return {"status": "blocked", "job": None, "errors": [mensaje_incierto(tracker_del_trabajo(original).nombre)]}
        if subir_igualmente and not original.get("duplicados_json"):
            return {"status": "blocked", "job": None,
                    "errors": [i18n.t("Solo se puede subir igualmente una subida que falló por duplicado.")]}
        item_id = original.get("library_item_id")
        if not item_id:
            return {"status": "blocked", "errors": [i18n.t("El job original no tiene un elemento de biblioteca asociado.")], "job": None}
        # Solo la punta de la cadena: reintentar un intento anterior abría una segunda punta para el mismo
        # elemento (y, si la punta ya estaba completada, volvía a subir lo ya subido).
        siguiente = conn.execute("SELECT id FROM upload_jobs WHERE retry_of_job_id = ? ORDER BY id DESC LIMIT 1",
                                 (original_job_id,)).fetchone()
        if siguiente:
            activa = trabajo_activo(conn, item_id)
            if activa:  # doble clic en «Reintentar»: el primero ya está en marcha
                return {"status": "blocked", "job": activa,
                        "errors": [i18n.t("Ya hay una subida en curso para este contenido.")]}
            return {"status": "blocked", "job": get_upload_job(siguiente[0], conn=conn), "errors": [
                i18n.t("Ya se reintentó (subida #{job_id}): reintenta el último intento de la cadena.",
                       job_id=siguiente[0])]}

        row = conn.execute("SELECT * FROM library_items WHERE id = ?", (item_id,)).fetchone()
        item = row_to_dict(row)
        if not item:
            return {"status": "blocked", "errors": [i18n.t("El elemento ya no existe en la biblioteca.")], "job": None}

        # Carry forward the original job's manual choices, if it had any.
        # nomenclature_proposal_id is only ever set for a MANUAL upload
        # (queue_upload_for_item) — its absence here means the original was
        # automatic, so leaving it None makes this retry auto-detect from
        # scratch too, same as today. remux_snapshot/checks are copied purely
        # for display continuity (the pipeline always rewrites them for real
        # once it runs) — they play no part in re-derivation.
        def _load_json(column: str):
            raw = original.get(column)
            return json.loads(raw) if raw else None

        return _insert_and_start_queued_job(
            conn, item,
            request_item_id=original.get("request_item_id"),
            request_title=original.get("request_title"),
            request_url=original.get("request_url"),
            retry_of_job_id=original_job_id,
            retry_count=(original.get("retry_count") or 0) + 1,
            # Si la propuesta fijada era automática y de reglas viejas, ya caducó:
            # el reintento fija la vigente (la editada a mano se conserva tal cual).
            **_propuesta_del_reintento(original, item_id, conn, _load_json),
            remux_overrides=_load_json("remux_overrides_json"),
            remux_snapshot=_load_json("remux_snapshot_json"),
            checks=_load_json("checks_snapshot_json"),
            season_overrides=_load_json("season_overrides_json"),
            reutiliza_preparacion=(not desde_el_principio
                                   and resume_from(original.get("status"), original.get("etapa_parada")) is not None),
            # El reintento sigue en el mismo lote (el camino heredado retry_upload_job no lo hereda a propósito:
            # crea filas 'ready' que no cuentan como activas).
            lote_id=original.get("lote_id"),
            # Lo elegido a mano para la subida original sigue valiendo para su reintento.
            anonimo=None if original.get("anonimo") is None else bool(original.get("anonimo")),
            personal_release=None if original.get("personal_release") is None else bool(original.get("personal_release")),
            tracker=original.get("tracker") or trackers.POR_DEFECTO,
            copia_de_job_id=original.get("copia_de_job_id"),
            descripcion=original.get("descripcion"), personal_signature=bool(original.get("personal_signature")),
            trailer=original.get("trailer"), intake_approval=original["intake_approval"],
            subir_igualmente=subir_igualmente,
            # The checks above read `original` before the insert's transaction: repeated there against the row as it
            # is then, since its worker may record the tracker's acceptance in between.
            reintento_confirmado=confirmar_incierta,
        )
    finally:
        if own:
            conn.close()


def queue_copia_a_otro_tracker(conn, fuente: dict, tracker: str, *, lote_id: str | None = None,
                               written: list | None = None) -> dict:
    """«Subir también a…»: encola la subida a `tracker` de lo que `fuente` (una subida completada a otro tracker) ya
    sembró, con su mismo fichero de la carpeta de subidas. Fija la propuesta de nombre y los ajustes del pack de
    `fuente` para que salga el mismo nombre; si aun así saliera otro, la preparación falla (_paso_preparar).
    services/also_upload.py comprueba antes que se puede."""
    item = row_to_dict(conn.execute("SELECT * FROM library_items WHERE id = ?",
                                    (fuente.get("library_item_id"),)).fetchone())
    if not item:
        return {"status": "blocked", "errors": [i18n.t("El elemento ya no existe en la biblioteca.")], "job": None}
    # Una subida de antes de exigir idioma en cada pista: su archivo siembra, y retocarlo rompería ese torrent.
    sin_idioma = _sin_idioma_preparado(fuente.get("prepared_path"))
    if sin_idioma:
        return {"status": "blocked", "job": None, "errors": [_untagged_seeded(sin_idioma, fuente["id"])]}

    def _json(columna: str):
        try:
            return json.loads(fuente[columna]) if fuente.get(columna) else None
        except ValueError:
            return None

    latest = _find_latest_job_for_item(conn, item["id"], tracker)
    return _insert_and_start_queued_job(
        conn, item,
        retry_of_job_id=latest["id"] if latest else None,
        retry_count=(latest.get("retry_count") or 0) + 1 if latest else 0,
        nomenclature_proposal_id=fuente.get("nomenclature_proposal_id"),
        nomenclature_snapshot=_json("nomenclature_snapshot_json"),
        # Los idiomas elegidos en «Ver pistas» de la fuente: el mismo fichero preparado los lleva.
        remux_overrides=_json("remux_overrides_json"),
        remux_snapshot=_json("remux_snapshot_json"),
        season_overrides=_json("season_overrides_json"),
        lote_id=lote_id,
        tracker=tracker,
        copia_de_job_id=fuente["id"],
        copia_de_estado=tuple(fuente.get(c) for c in _COPY_SOURCE_STATE),
        # La misma descripción propia que llevó en el otro tracker.
        descripcion=fuente.get("descripcion"), personal_signature=bool(fuente.get("personal_signature")),
        trailer=fuente.get("trailer"),
        written=written,
    )


def reconcile_interrupted_jobs(conn=None) -> int:
    """Marca como fallidos los jobs que se quedaron a medias al pararse la app.

    Un job en estado activo ('queued', 'staging', 'preparing', 'running')
    depende de un hilo o un subproceso de ESTE proceso. Si la aplicación
    acaba de arrancar, ninguno de ellos existe: murieron con el proceso
    anterior. La fila, en cambio, sobrevive en la base.

    Sin esto, un `docker compose down` a media subida dejaba el job congelado
    para siempre, con su barra a medias y sin nadie que lo moviera.

    Se marcan como 'failed' y no como 'cancelled' porque nadie los canceló:
    se interrumpieron. Y failed es reintentable, que es lo que hace falta.

    Devuelve cuántos se reconciliaron. Nunca lanza.
    """
    own = conn is None
    conn = conn or connect()
    try:
        rows = conn.execute(
            "SELECT id, title, status, torrent_subido, tracker, post_iniciado_at, result_torrent_id, prepared_path "
            "FROM upload_jobs WHERE status IN ({})".format(
                ",".join("?" * len(ACTIVE_JOB_STATUSES))),
            tuple(ACTIVE_JOB_STATUSES),
        ).fetchall()
        parada, parametros_parada = asignacion_etapa_parada()
        from .upload_execution.comun import mensaje_incierto
        from .upload_execution.reenvio_qbit import reenvio_posible
        for row in rows:
            nombre = trackers.obtener(row["tracker"] or trackers.POR_DEFECTO).nombre
            # Once marked failed below; without the torrent's id or its files the resend is refused, so the next
            # step is checking the tracker instead (reenvio_posible).
            reenviable = bool(row["torrent_subido"]) and reenvio_posible({**dict(row), "status": "failed"})
            if reenviable:
                siguiente = i18n.t("El torrent ya está en {tracker}: usa «Reenviar a qBittorrent».", tracker=nombre)
            elif row["torrent_subido"]:
                siguiente = i18n.t("El torrent ya llegó a {tracker}: comprueba que sigue ahí; si lo han borrado, "
                                   "quita su torrent de qBittorrent (con sus datos, o su archivo de la carpeta de "
                                   "subidas, solo si ningún otro torrent los siembra) y borra esta subida de la lista"
                                   " antes de volver a subirlo con «Subir».",
                                   tracker=nombre)
            elif row["post_iniciado_at"]:
                siguiente = mensaje_incierto(nombre)
            else:
                siguiente = i18n.t("Puedes reintentar la subida.")
            conn.execute(
                "UPDATE upload_jobs SET status = 'failed', stage = 'failed', "
                f"finished_at = ?, updated_at = ?, error_message = ?, {parada} WHERE id = ?",
                (_now_iso(), _now_iso(),
                 i18n.t("Interrumpido al pararse la aplicación. {next}", next=siguiente),
                 *parametros_parada, row["id"]),
            )
            conn.commit()
            try:
                from .upload_execution import append_upload_log
                append_upload_log(
                    row["id"], "error",
                    # Its torrent is on the tracker: retrying is refused (torrent_ya_subido), the resend seeds it.
                    i18n.t("La aplicación se detuvo mientras esta subida estaba en marcha, con su torrent ya en "
                           "{tracker}. Marcada como fallida; no se reintenta: usa «Reenviar a qBittorrent» para "
                           "sembrarla.", tracker=nombre) if reenviable else
                    i18n.t("La aplicación se detuvo mientras esta subida estaba en marcha, con su torrent ya en "
                           "{tracker}. Marcada como fallida; no se reintenta: comprueba en {tracker} que el torrent "
                           "sigue ahí; si lo han borrado, quita su torrent de qBittorrent (con sus datos, o su archivo de la carpeta de "
                           "subidas, solo si ningún otro torrent los siembra) y borra esta subida de la lista antes de volver a subirlo con "
                           "«Subir».", tracker=nombre)
                    if row["torrent_subido"] else
                    i18n.t("La aplicación se detuvo con esta subida en cola, antes de empezarla. Marcada como fallida "
                           "para poder reintentarla.")
                    if row["status"] == "queued" else
                    i18n.t("La aplicación se detuvo mientras esta subida estaba en marcha. "
                           "Marcada como fallida para poder reintentarla. Revisa el archivo antes: "
                           "pudo quedarse a medio renombrar."),
                    stream="system",
                )
            except Exception:
                logger.warning("No se pudo registrar el log del job %s", row["id"], exc_info=True)
        if rows:
            logger.info("Reconciliados %d job(s) interrumpidos al arrancar", len(rows))
        # A direct start that was waiting for its slot ('ready' at the queued stage) has no thread after a restart:
        # back to plain 'ready', or it would keep blocking resends and retries of the same content.
        from .upload_execution.comun import ETAPA_ESPERANDO_TURNO
        conn.execute("UPDATE upload_jobs SET stage = 'preflight', updated_at = ? WHERE status = 'ready' AND stage = ?",
                     (_now_iso(), ETAPA_ESPERANDO_TURNO))
        conn.commit()
        listas = _fallar_listas_sin_lanzar(conn)
        # Un reenvío a qBittorrent que murió con el proceso: falla el reenvío, la subida sigue como estaba.
        reenvios = conn.execute("SELECT id FROM upload_jobs WHERE reenvio_qbit_estado = 'en_curso'").fetchall()
        conn.execute("UPDATE upload_jobs SET reenvio_qbit_estado = 'fallido', reenvio_qbit_at = ? "
                     "WHERE reenvio_qbit_estado = 'en_curso'", (_now_iso(),))
        conn.commit()
        if rows or reenvios or listas:
            wake_upload_dispatcher()
        # The links of an upload deleted just before the app stopped.
        from .upload_execution.ciclo_de_vida import quitar_enlaces_pendientes
        from .upload_folder import LINKS_LOCK
        with LINKS_LOCK:
            try:
                quitar_enlaces_pendientes(conn)
            except Exception:
                conn.rollback()
                logger.warning("No se pudieron quitar los enlaces de una subida borrada", exc_info=True)
        for row in reenvios:
            try:
                from .upload_execution import append_upload_log
                append_upload_log(row["id"], "error", i18n.t("La aplicación se detuvo durante el reenvío a "
                                                             "qBittorrent; queda como fallido."), stream="system")
            except Exception:
                logger.warning("No se pudo registrar el log del job %s", row["id"], exc_info=True)
        return len(rows) + listas
    except Exception:
        logger.warning("No se pudieron reconciliar los jobs interrumpidos", exc_info=True)
        return 0
    finally:
        if own:
            conn.close()


def _fallar_listas_sin_lanzar(conn) -> int:
    """At startup, fails the 'ready' rows the upload pipeline (or a legacy retry) left between preparing and
    launching Uploadrr: their thread died with the previous process and nothing starts them again. The interface
    hides 'ready', so they could not be cancelled or deleted, stayed the tip of their retry chain and kept their
    batch from finishing. Uploadrr never ran for them (a job is 'running' before it is launched).

    A row an old version's `upload preflight` left (the only ones with `preflight_json`) is left alone: failed, it
    would be the item's latest job and hide that an earlier upload may already be on the tracker.
    Returns how many it failed."""
    parada, parametros_parada = asignacion_etapa_parada()
    ids = [r["id"] for r in conn.execute(
        "SELECT id FROM upload_jobs WHERE status = 'ready' AND preflight_json IS NULL").fetchall()]
    falladas = 0
    for job_id in ids:
        cur = conn.execute(
            "UPDATE upload_jobs SET status = 'failed', stage = 'failed', "
            f"finished_at = ?, updated_at = ?, error_message = ?, {parada} "
            "WHERE id = ? AND status = 'ready' AND preflight_json IS NULL",
            (_now_iso(), _now_iso(),
             # The same message as an interrupted running job: the batch brake does not count it (batches._APP_MARKERS).
             i18n.t("Interrumpido al pararse la aplicación. {next}", next=i18n.t("Puedes reintentar la subida.")),
             *parametros_parada, job_id),
        )
        conn.commit()
        if not cur.rowcount:
            continue
        falladas += 1
        try:
            from .upload_execution import append_upload_log
            append_upload_log(job_id, "error", i18n.t(
                "La aplicación se detuvo con esta subida preparada y antes de lanzar Uploadrr. Marcada como fallida "
                "para poder reintentarla."), stream="system")
        except Exception:
            logger.warning("No se pudo registrar el log del job %s", job_id, exc_info=True)
    if falladas:
        logger.info("Marcados como fallidos %d job(s) preparados que no llegaron a lanzarse", falladas)
    return falladas


def job_was_cancelled(job_id: int, conn=None) -> bool:
    """Si alguien pulsó Cancelar mientras esto preparaba ficheros.

    La preparación no se puede abortar a media faena (puede estar renombrando
    o remuxeando), así que Cancelar solo deja la marca y el trabajo se rinde
    en el siguiente punto limpio, entre fases."""
    own = conn is None
    conn = conn or connect()
    try:
        row = conn.execute("SELECT status FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
        return bool(row) and row["status"] in ("cancelled", "failed")
    finally:
        if own:
            conn.close()


def _mark(job_id: int, *, stage: str, status: str = "preparing", **extra) -> bool:
    """Avanza de fase. Devuelve False si el job ya estaba cancelado.

    El WHERE excluye los estados terminales: sin él, un trabajo que siguiera
    vivo tras un Cancelar resucitaría la fila en la siguiente fase y el job
    volvería a parecer en marcha.
    """
    return escribir_estado(
        job_id, salvo=("cancelled", "failed"),
        status=status, stage=stage, **extra,
    )


def _write_snapshot(job_id: int, column: str, data, conn) -> None:
    """Persist a read-only snapshot (nomenclature field breakdown or applied
    remux track plan) so the job detail page can show it after the fact —
    neither survives anywhere else once nomenclature.py/mkv_remux.py return."""
    conn.execute(
        f"UPDATE upload_jobs SET {column} = ? WHERE id = ?",
        (json.dumps(data, ensure_ascii=False, default=str), job_id),
    )
    conn.commit()


def _fail(job_id: int, message: str, *, desde: tuple[str, ...] | None = None, desde_etapa: str | None = None) -> None:
    """Marca el trabajo como fallido, salvo que el usuario ya lo hubiera
    cancelado.

    La guardia es la misma que documenta upload_execution._finalize_job_status,
    y por el mismo motivo: cancelar es una decisión del usuario y el sistema no
    puede pisarla. Sin ella, cancelar mientras preparaba y que fallara algo
    justo después (un fichero que ya no está, mkvmerge que devuelve error)
    dejaba la fila en Fallido, así que el usuario no veía lo que había hecho.

    Sin una guardia más estricta, volver a marcar como fallido algo ya fallido
    actualiza el mensaje al más reciente."""
    from .upload_execution import append_upload_log, _notify_upload_failed
    escrito = escribir_estado(
        job_id, salvo=("cancelled",), desde=desde, desde_etapa=desde_etapa,
        status="failed", stage="failed",
        error_message=message, finished_at=_now_iso(),
    )
    conn = connect()
    try:
        if not escrito:
            row = conn.execute("SELECT status FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None or row["status"] != "cancelled":
                return  # neither a missing row nor another owner's job gets a cancellation log
            # Ya estaba cancelado: se deja constancia en su registro, porque el
            # error ocurrió de verdad y explica por qué se paró donde se paró.
            append_upload_log(job_id, "warning",
                              i18n.t("Error posterior a la cancelación: {error}", error=message),
                              stream="system", conn=conn)
            return
        append_upload_log(job_id, "error", message, stream="system", conn=conn)
    finally:
        conn.close()
    logger.warning("Job %s en cola falló durante la preparación: %s", job_id, message)
    _notify_upload_failed(job_id, message)


def _propuesta_vigente(item_id: int, conn) -> dict | None:
    """La propuesta de nomenclatura que vale ahora para este elemento.

    build_nomenclature_proposal() devuelve la guardada si es editada a mano o si
    su huella (fichero y versión de las reglas) sigue siendo la actual, y si no
    la rehace y la guarda. Así una automática de reglas viejas no llega a la subida."""
    from .nomenclature import build_nomenclature_proposal, get_latest_nomenclature_proposal
    # Sin ninguna guardada no se crea aquí: la hace el paso de nomenclatura del trabajo.
    if not get_latest_nomenclature_proposal(item_id, conn=conn):
        return None
    propuesta = build_nomenclature_proposal(item_id, conn=conn)
    return propuesta if propuesta and propuesta.get("id") else None


def _propuesta_manual_fijada(job_id: int, conn) -> dict | None:
    """La propuesta editada a mano que fija el trabajo (p. ej. un reintento): la que aplicará _paso_nombre aunque haya
    otra posterior. None si no fija ninguna o no está editada."""
    fijada = conn.execute(
        "SELECT p.* FROM upload_jobs j JOIN nomenclature_proposals p ON p.id = j.nomenclature_proposal_id "
        "WHERE j.id = ?", (job_id,)).fetchone()
    return dict(fijada) if fijada and fijada["fields_json"] else None


def _propuesta_del_reintento(original: dict, item_id: int, conn, cargar) -> dict:
    """La propuesta que fija un reintento: la del trabajo original si sigue
    vigente, o la que la sustituye. Un trabajo automático no fijaba ninguna y
    el reintento tampoco."""
    if not original.get("nomenclature_proposal_id"):
        return {"nomenclature_proposal_id": None,
                "nomenclature_snapshot": cargar("nomenclature_snapshot_json")}
    fijada = conn.execute("SELECT fields_json FROM nomenclature_proposals WHERE id = ?",
                          (original["nomenclature_proposal_id"],)).fetchone()
    if fijada and fijada["fields_json"]:
        # Editada a mano: lo que el usuario escribió no lo sustituye otra propuesta posterior.
        return {"nomenclature_proposal_id": original["nomenclature_proposal_id"],
                "nomenclature_snapshot": cargar("nomenclature_snapshot_json")}
    propuesta = _propuesta_vigente(item_id, conn)
    if not propuesta or propuesta["id"] == original["nomenclature_proposal_id"]:
        return {"nomenclature_proposal_id": original["nomenclature_proposal_id"],
                "nomenclature_snapshot": cargar("nomenclature_snapshot_json")}
    return {"nomenclature_proposal_id": propuesta["id"], "nomenclature_snapshot": propuesta}


def _season_upload_preconditions(conn, tracker: str = trackers.POR_DEFECTO) -> list[str]:
    """The generic (not season-specific) preconditions
    upload_preflight.validate_upload_preconditions() checks for a single
    file — uploadrr path/script + the job's tracker's and TMDb API keys. Season-specific
    concerns (episodes consistent, complete, all in the same folder) are
    already covered by build_season_pack_plan() before this ever runs."""
    from .uploadrr_contract import get_runtime_settings

    errors: list[str] = []
    uploadrr_path = get_runtime_settings(conn)["uploadrr_path"]
    if not uploadrr_path:
        errors.append(i18n.t("Ruta de Uploadrr no configurada (uploadrr.path)."))
    elif not os.path.exists(uploadrr_path):
        errors.append(i18n.t("Ruta de Uploadrr no existe: {path}", path=uploadrr_path))
    from .upload_preflight import errores_de_claves
    return errors + errores_de_claves(conn, tracker)


def _check_generic_upload_preconditions(job_id: int, item_id: int, is_season: bool, conn) -> bool:
    """Fail-fast subset of what _populate_ready() checks later, restricted to
    the parts that do NOT depend on the file already being renamed/remuxed —
    Uploadrr path/config, eMuwarez/TMDb keys (via _season_upload_preconditions,
    generic despite its name — reused here for both branches) and, for a
    single file, whether its current nomenclature proposal is blocked.

    Runs right after the integrity check, before nomenclature/remux, as part
    of the merged "verificacion_presubida" phase — so missing configuration
    fails immediately instead of after spending time on nomenclature/remux.
    The remaining, path-dependent checks (file existence, prepared_path,
    command preview) still run later, unchanged, in _populate_ready()."""
    errors = _season_upload_preconditions(conn, _tracker_del_trabajo(job_id, conn))
    # También aquí: «Subir también a…», un reintento o una automática no pasan por el asistente.
    from .upload_checks import copia_no_subible_de
    if motivo := copia_no_subible_de(conn, item_id)[0]:
        errors.append(motivo)
    if not is_season:
        # La vigente, no la última guardada: una automática bloqueada con reglas
        # viejas (p. ej. UND, que antes bloqueaba) haría fallar cada intento.
        fijada = _propuesta_manual_fijada(job_id, conn)
        manual_fijada = fijada is not None
        if manual_fijada:
            # Editada a mano y fijada por el trabajo (p. ej. un reintento): es la que se aplicará,
            # así que es la que se comprueba, aunque haya otra posterior.
            proposal = fijada
        else:
            proposal = _propuesta_vigente(item_id, conn)
        if proposal and not manual_fijada:
            # Si el trabajo fijaba una propuesta y se ha rehecho, fija la nueva: la vieja ya está
            # caducada y aplicarla pondría el nombre de antes.
            conn.execute(
                "UPDATE upload_jobs SET nomenclature_proposal_id = ?, nomenclature_snapshot_json = ? "
                "WHERE id = ? AND nomenclature_proposal_id IS NOT NULL AND nomenclature_proposal_id != ?",
                (proposal["id"], json.dumps(proposal, ensure_ascii=False, default=str), job_id, proposal["id"]),
            )
            conn.commit()
        if proposal and proposal.get("status") == "blocked":
            errors.append(i18n.t("Hay errores en la propuesta de nomenclatura que bloquean la subida."))
    if errors:
        _fail(job_id, "; ".join(errors))
        return False
    return True


def _tracker_del_trabajo(job_id: int, conn) -> str:
    """El id del tracker al que va el trabajo."""
    fila = conn.execute("SELECT tracker FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
    return (fila["tracker"] if fila else None) or trackers.POR_DEFECTO


def _ajustes_de_pack(season_overrides: dict | None, tracker: str = trackers.POR_DEFECTO) -> dict:
    """Lo editado a mano para un pack en el asistente, como argumentos de
    build_season_pack_plan() y apply_season_pack(). Con otro `tracker` que eMuwarez, también él (solo lo pasa quien
    llama a build_season_pack_plan: sus normas de idioma por capítulo)."""
    ajustes = season_overrides or {}
    salida = {f"{k}_override": ajustes.get(k) for k in ("source", "provider", "tag", "title")}
    # El idioma elegido para las pistas de audio sin idioma, por posición.
    salida["idiomas_audio"] = ajustes.get("idiomas") or None
    if tracker != trackers.POR_DEFECTO:
        salida["tracker"] = tracker
    return salida


def _overrides_de_pack(origen: str | None, season_overrides: dict | None, *, keep_named: bool = True) -> dict | None:
    """Los overrides de remux de UN capítulo del pack: los idiomas elegidos por
    posición de audio, pasados a los ids de pista de su fichero. Los mismos
    idiomas que build_season_pack_plan puso en el nombre, así que el nombre y
    las pistas dicen lo mismo. `keep_named` as in overrides_de_idiomas."""
    from .mkv_remux import build_track_plan, fijar_pistas, overrides_de_idiomas, read_tracks_json
    idiomas = (season_overrides or {}).get("idiomas")
    if not idiomas or not origen or not origen.lower().endswith(".mkv") or not os.path.isfile(origen):
        return None
    leido = read_tracks_json(origen)
    if not leido.get("ok"):
        return None
    # Fijadas a su pista: aún no se tiene el turno del archivo, y otra subida puede reordenarlo antes de aplicarlos.
    return fijar_pistas(overrides_de_idiomas(leido["data"], idiomas, keep_named=keep_named),
                        build_track_plan(leido["data"])["tracks"])


def _sin_idioma_preparado(ruta: str | None) -> tuple[str, list[int] | None] | None:
    """El primer fichero preparado (el fichero, o uno de la carpeta de un pack) con alguna pista de audio sin idioma
    (und), y sus posiciones; None si no hay. Un MKV cuyas pistas no se leen va con None: no se sabe. El elegido en
    «Ver pistas» no llega con las pistas en «Ninguno» ni cuando el archivo no se puede editar. Lo que no es MKV no se
    mira: la app no lo etiqueta. Sin mkvmerge no se puede mirar nada, como en la integridad."""
    from .mkv_remux import check_mkvmerge_available, idiomas_de_las_pistas
    if not ruta or not check_mkvmerge_available()["available"]:
        return None
    ficheros = [os.path.join(ruta, n) for n in sorted(os.listdir(ruta))] if os.path.isdir(ruta) else [ruta]
    for fichero in ficheros:
        if not (fichero.lower().endswith(".mkv") and os.path.isfile(fichero)):
            continue
        pistas = idiomas_de_las_pistas(fichero, only_tags=True)
        if pistas is None:
            return fichero, None
        sin = [i for i, c in enumerate(pistas, 1) if c == "UND"]
        if sin:
            return fichero, sin
    return None


def _untagged_seeded(untagged: tuple[str, list[int] | None], job_id: int) -> str:
    """Why the file upload `job_id` seeds, with what _sin_idioma_preparado found in it, goes to no other tracker."""
    fichero, pistas = untagged
    if pistas is None:
        return i18n.t("{reason} Es el archivo que siembra la subida #{job_id}: no se sube a otro tracker.",
                      reason=_no_se_lee(fichero), job_id=job_id)
    return i18n.t("«{file}»: la pista de audio {tracks} no tiene idioma (und) en el archivo que siembra la subida "
                  "#{job_id}, y retocarlo rompería ese torrent: no se sube a otro tracker.",
                  file=os.path.basename(fichero), tracks=", ".join(map(str, pistas)), job_id=job_id)


def _no_se_lee(fichero: str) -> str:
    """Por qué no se sube un MKV cuyas pistas no se leen, con lo que dice mkvmerge."""
    from .mkv_remux import read_tracks_json
    return i18n.t("«{file}»: no se pudo comprobar el idioma de las pistas ({error}).",
                  file=os.path.basename(fichero), error=read_tracks_json(fichero).get("error"))


def _populate_ready(job_id: int, item_id: int, conn, season_overrides: dict | None = None,
                    applied: dict | None = None) -> bool:
    """Recompute preconditions + command preview NOW (after rename/remux, so
    prepared_path reflects the final file) and, if ok, flip the SAME job row
    to 'ready'.

    `applied`: the proposal _paso_nombre named the file with. Another saved since then must not name the torrent
    differently from its file. Without it, the job's pinned hand-edited one, else the latest."""
    from .upload_preflight import validate_upload_preconditions, build_uploadrr_command_preview

    row = conn.execute("SELECT * FROM library_items WHERE id = ?", (item_id,)).fetchone()
    item = row_to_dict(row)
    if not item:
        _fail(job_id, i18n.t("El elemento ya no existe en la biblioteca."))
        return False
    tracker = _tracker_del_trabajo(job_id, conn)
    preparado = conn.execute("SELECT prepared_path FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()[0]
    from .emu_format import audio_sin_idioma
    from .tracker_rules import non_mkv_notice
    # A disc folder is prepared as a folder: its notice goes by the library's stream.
    aviso = (non_mkv_notice(item.get("path")) if disc_folder_root(item.get("path"))
             else non_mkv_notice(preparado) if preparado and os.path.isfile(preparado) else None)
    if aviso and audio_sin_idioma(item.get("audio_languages")):
        from .upload_execution import append_upload_log
        append_upload_log(job_id, "warning", i18n.t("Una pista de audio no tiene idioma (und). {notice}", notice=aviso),
                          stream="system", conn=conn)
    sin_idioma = _sin_idioma_preparado(preparado)
    if sin_idioma:
        from .tracker_rules import untagged_audio_reason
        _fail(job_id, _no_se_lee(sin_idioma[0]) if sin_idioma[1] is None else (
            i18n.t("«{file}»: {reason} Si ya lo elegiste, no se pudo escribir en el archivo preparado: mira el "
                   "registro de la preparación.", file=os.path.basename(sin_idioma[0]),
                   reason=untagged_audio_reason(sin_idioma[1]))))
        return False

    if item.get("item_type") == "season":
        # validate_upload_preconditions() hard-blocks on `if not path`, and a
        # season row has no `path` of its own (only its episodes do) — a
        # season-specific precondition check replaces it.
        from .season_pack import build_season_pack_plan

        plan = build_season_pack_plan(item_id, conn=conn, cancelable=False,
                                      **_ajustes_de_pack(season_overrides, tracker))
        if plan["status"] != "valid":
            _fail(job_id, "; ".join(plan.get("errors") or [i18n.t("No se pudo preparar el pack de temporada.")]))
            return False

        errors = _season_upload_preconditions(conn, tracker)
        if errors:
            _fail(job_id, "; ".join(errors))
            return False

        # A synthetic item-like dict so build_uploadrr_command_preview() (and,
        # inside it, uploadrr_contract.validate_uploadrr_emu_contract) runs
        # the SAME safety checks (allowed_roots, python_path, script
        # existence) a single file's command preview gets, instead of
        # hand-building the command dict and skipping them.
        synthetic_item = {
            "path": None,
            "prepared_path": plan.get("pack_folder"),
            "item_type": "season",
            "title": plan.get("season_pack_title"),
            "tmdb_id": plan.get("tmdb_id"),
            "resolution": plan.get("resolution"),
            "season": plan.get("season_number"),
            "episode": None,
            "release_format": plan.get("source"),
        }
        command_preview = build_uploadrr_command_preview(synthetic_item, None, None, conn=conn, tracker=tracker,
                                                         variante=plan.get("variante"))
        return _marcar_lista(job_id, command_preview, conn, grupo=plan.get("release_tag"), tracker=tracker)

    proposal_row = conn.execute(
        "SELECT * FROM nomenclature_proposals WHERE library_item_id = ? AND status != 'expired' "
        "ORDER BY created_at DESC LIMIT 1",
        (item_id,),
    ).fetchone()
    proposal = applied or _propuesta_manual_fijada(job_id, conn) or row_to_dict(proposal_row)

    preconditions = validate_upload_preconditions(item, proposal=proposal, conn=conn, tracker=tracker)
    if not preconditions["ok"]:
        _fail(job_id, "; ".join(preconditions["errors"]))
        return False

    # La categoría en otro tracker (`--variante`): sus normas, que se vuelven a mirar aquí, justo antes de lanzar
    # (los idiomas pueden haber cambiado desde que se encoló). eMuwarez no lleva nunca.
    variante = None
    if tracker != trackers.POR_DEFECTO:
        from .media_info_service import with_prepared_file_languages
        from .mkv_remux import idiomas_de_las_pistas
        from .tracker_rules import rules_for_upload
        # Con los idiomas del fichero preparado, que ya lleva los elegidos en «Ver pistas»: sus subtítulos también
        # (MediaInfo distingue el latino), y no los del fichero de la biblioteca, que se leería sin lo elegido.
        leido = with_prepared_file_languages(item, preparado)
        pistas = idiomas_de_las_pistas(preparado, solo_principales=True)
        if pistas:
            item = {**item, "audio_languages": " / ".join(dict.fromkeys(pistas))}
        rules_item = {**item, "audio_languages": item["audio_languages"] if pistas else leido.get("audio_languages"),
                      "subtitle_languages": leido.get("subtitle_languages")}
        reglas = rules_for_upload(conn, rules_item, tracker, proposal=proposal, read_file=False)
        if not reglas.permitido:
            _fail(job_id, reglas.motivo)
            return False
        variante = reglas.variante
    command_preview = build_uploadrr_command_preview(item, proposal, None, conn=conn, tracker=tracker,
                                                     variante=variante)
    return _marcar_lista(job_id, command_preview, conn, grupo=(proposal or {}).get("release_tag"), tracker=tracker)


def _opciones_elegidas(job_id: int, conn) -> dict:
    """Anónimo / Personal release elegidos a mano en el asistente para este trabajo (None: lo que diga el grupo)."""
    fila = conn.execute("SELECT anonimo, personal_release FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
    if not fila:
        return {}
    return {"anonimo": None if fila[0] is None else bool(fila[0]),
            "personal_release": None if fila[1] is None else bool(fila[1])}


# How far up a chain of «Subir también a…» copies adopted_ancestor_id looks (a guard; real chains are a few long).
_MAX_COPY_CHAIN = 50


def adopted_ancestor_id(conn, job_id: int) -> int | None:
    """The record of an upload made outside eMuwarr (`adoptada_qbit_hash`) that `job_id` is, or that it comes from
    through its chain of «Subir también a…» copies (`copia_de_job_id`); None for one that doesn't. Only that chain
    counts: an upload made with eMuwarr of the same file is not a copy of it."""
    fila = conn.execute(
        "WITH RECURSIVE chain(id, source, adopted, depth) AS ("
        " SELECT id, copia_de_job_id, adoptada_qbit_hash, 0 FROM upload_jobs WHERE id = ?"
        " UNION ALL SELECT u.id, u.copia_de_job_id, u.adoptada_qbit_hash, c.depth + 1"
        " FROM upload_jobs u JOIN chain c ON u.id = c.source WHERE c.adopted IS NULL AND c.depth < ?)"
        " SELECT id FROM chain WHERE adopted IS NOT NULL LIMIT 1", (job_id, _MAX_COPY_CHAIN)).fetchone()
    return fila[0] if fila else None


def _takes_its_own_name(conn, source_id: int, tracker: str) -> bool:
    """Whether a copy of `source_id` to `tracker` takes the current nomenclature: to eMuwarez, one that is or comes from
    an upload made outside eMuwarr, whose name follows another tracker's rules."""
    return tracker == trackers.EMU.id and adopted_ancestor_id(conn, source_id) is not None


def copied_name(conn, source: dict | None, item: dict, tracker: str) -> dict | None:
    """The proposal a «Subir también a…» copy of a single file goes out with: the one its source upload was named with,
    whatever was saved since. None when it takes the current one: no snapshot, or _takes_its_own_name."""
    if not source or item.get("item_type") == "season":
        return None
    try:
        name = json.loads(source["nomenclature_snapshot_json"] or "null")
    except ValueError:
        return None
    return None if not name or _takes_its_own_name(conn, source["id"], tracker) else name


def _copy_source(conn, source_id: int | None) -> dict | None:
    """What copied_name and the language rules need of a copy's source upload."""
    return row_to_dict(conn.execute("SELECT id, prepared_path, nomenclature_snapshot_json FROM upload_jobs "
                                    "WHERE id = ?", (source_id,)).fetchone()) if source_id else None


def _titulo_de_la_copia(job_id: int, conn) -> str | None:
    """«Subir también a…»: el nombre con que se publicó la subida de origen (su `-mt`), aunque la nomenclatura haya
    cambiado luego. None si no es una copia o si lleva la suya (_takes_its_own_name)."""
    fila = conn.execute(
        "SELECT f.uploadrr_command_json, f.nomenclature_snapshot_json, f.prepared_path, f.id, "
        "j.tracker FROM upload_jobs j JOIN upload_jobs f ON f.id = j.copia_de_job_id WHERE j.id = ?",
        (job_id,)).fetchone()
    if not fila or _takes_its_own_name(conn, fila[3], fila[4] or trackers.POR_DEFECTO):
        return None
    for crudo, clave in ((fila[0], "title"), (fila[1], "proposed_torrent_name")):
        try:
            titulo = (json.loads(crudo or "null") or {}).get(clave)
        except (ValueError, AttributeError):
            titulo = None
        if titulo:
            return titulo
    ruta = fila[2] or ""
    return (os.path.splitext(os.path.basename(ruta))[0] if os.path.isfile(ruta) else os.path.basename(ruta)) or None


def _grupo_de_la_copia(job_id: int, conn, grupo: str | None) -> str | None:
    """A «Subir también a…» copy goes out with the source upload's file and name (_paso_enlace restores its snapshot),
    so its group is that name's, not the one of a proposal saved since; any other job keeps `grupo`."""
    fila = conn.execute("SELECT copia_de_job_id, nomenclature_snapshot_json FROM upload_jobs WHERE id = ?",
                        (job_id,)).fetchone()
    if not fila or not fila[0] or not fila[1]:
        return grupo
    try:
        nombre = json.loads(fila[1]) or {}
    except ValueError:
        return grupo
    return nombre["release_tag"] if isinstance(nombre, dict) and "release_tag" in nombre else grupo


def _marcar_lista(job_id: int, command_preview: dict, conn, *, grupo: str | None = None,
                  tracker: str = trackers.POR_DEFECTO) -> bool:
    """Deja el trabajo en 'ready' para arrancar Uploadrr.

    No toca prepared_path: el paso anterior ya dejó ahí el enlace de la
    carpeta de subidas, que es lo que Uploadrr tiene que recibir. Escribir
    aquí la ruta de la biblioteca hacía que un pack se subiera con la carpeta
    de Sonarr ("Season 1") en vez de la del release.

    Devuelve False si el usuario canceló mientras tanto: no se resucita.

    Aquí se decide también si va anónima y si es Personal release (`grupo`: el tag del nombre ya aplicado; las marcas
    de ese grupo en `tracker`), y se
    guarda con el resto del comando: es lo que lee la ejecución (upload_execution.consultas).
    """
    from .tracker_options import upload_options
    from .uploadrr_contract import RUNTIME_EMU, render_command_preview
    grupo = _grupo_de_la_copia(job_id, conn, grupo)
    opciones = upload_options(conn, grupo, tracker=tracker, **_opciones_elegidas(job_id, conn))
    command_preview = {**command_preview, **opciones}
    destino = trackers.obtener(tracker)
    flags_grupo: list[str] = []
    if destino.naming == trackers.NAMING_UPLOADRR:
        # The group that tracker's name carries, sent as `-g`/`-g0` (upload_execution.consultas).
        from .tracker_rules import group_reason, uploadrr_group
        from .uploadrr_contract import tipo_de_subida
        fila = conn.execute("SELECT i.* FROM upload_jobs j JOIN library_items i ON i.id = j.library_item_id "
                            "WHERE j.id = ?", (job_id,)).fetchone()
        command_preview["tag"] = uploadrr_group(conn, dict(fila) if fila else {}, grupo)
        motivo = group_reason(destino, tipo_de_subida(command_preview.get("release_format"), destino.uploadrr),
                              command_preview["tag"])
        if motivo:
            _fail(job_id, motivo)
            return False
        flags_grupo = ["-g", command_preview["tag"]] if command_preview["tag"] else ["-g0"]
    titulo = _titulo_de_la_copia(job_id, conn)
    if titulo:
        command_preview["title"] = titulo
    if command_preview.get("runtime_type") == RUNTIME_EMU and isinstance(command_preview.get("command_args"), list):
        # La vista previa del comando (detalle de la subida) enseña las mismas banderas que se lanzarán.
        args = list(command_preview["command_args"])
        if titulo and "-mt" in args[:-1]:
            args[args.index("-mt") + 1] = titulo
        args += (flags_grupo + (["-a"] if opciones["anon"] else [])
                 + (["-pr"] if opciones["personal_release"] else []))
        if args != command_preview["command_args"]:
            command_preview["command_args"] = args
            command_preview["command_preview"] = render_command_preview(args)
    return escribir_estado(
        job_id, salvo=("cancelled", "failed"), status="ready", stage="preflight",
        uploadrr_command_json=json.dumps(command_preview, ensure_ascii=False),
        error_message=None, conn=conn,
    )


def _fuera_de_raices(path: str, conn) -> bool:
    """True si el fichero de la biblioteca cae fuera de uploadrr.allowed_roots.

    Se mira antes de renombrar, remuxear o enlazar: la ruta la da Radarr/Sonarr.
    """
    from .uploadrr_contract import get_allowed_roots, path_within_allowed_roots
    return not path_within_allowed_roots(path, get_allowed_roots(conn))


def _check_season_integrity(job_id: int, season_id: int, conn) -> bool:
    """Season equivalent of the single-file integrity stage below — same
    three checks (accessible / MediaInfo reads it / mkvtoolnix reads it),
    run per available episode, failing with the specific episode's number
    so the user knows which file to fix."""
    from .season_pack import _get_season_episodes
    from ..models import LocalStatus
    from .mkv_remux import check_mkvmerge_available, read_tracks_json
    from .media_info_service import mediainfo_available, read_media_info_summary
    from .path_mapping import resolve_local_path
    from .upload_execution import append_upload_log
    from .uploadrr_contract import motivo_formato_no_subible

    episodes = _get_season_episodes(season_id, conn=conn)
    available = [e for e in episodes if e.get("local_status") == LocalStatus.AVAILABLE.value]
    if not available:
        _fail(job_id, i18n.t("La temporada no tiene ningún episodio disponible."))
        return False
    total = len(available)
    for idx, ep in enumerate(available):
        episodio = ep.get("episode_number")
        append_upload_log(
            job_id, "info", i18n.t("Comprobando integridad: capítulo {episode} ({n}/{total})…", episode=episodio,
                                   n=idx + 1, total=total),
            stream="system", conn=conn,
        )
        ep_path = resolve_local_path(ep.get("path"), conn=conn) or ep.get("path")
        if not ep_path or not os.path.isfile(ep_path):
            _fail(job_id, i18n.t("El archivo del capítulo {episode} no es accesible: {path}", episode=episodio,
                                 path=ep_path or ep.get("path") or i18n.t("(sin ruta)")))
            return False
        if _fuera_de_raices(ep_path, conn):
            _fail(job_id, i18n.t("El archivo del capítulo {episode} está fuera de los allowed_roots configurados: "
                                 "{path}", episode=episodio, path=ep_path))
            return False
        if motivo := motivo_formato_no_subible(ep_path, in_pack=True):
            _fail(job_id, i18n.t("Capítulo {episode}: {reason}", episode=episodio, reason=motivo))
            return False
        if mediainfo_available():
            # The stored path: read_media_info_summary maps it itself, and mapping ep_path again would miss the file.
            info = read_media_info_summary(ep.get("path"))
            if not info:
                _fail(job_id, i18n.t("MediaInfo no pudo leer el archivo del capítulo {episode} (posible corrupción).",
                                     episode=episodio))
                return False
        if ep_path.lower().endswith(".mkv") and check_mkvmerge_available().get("available"):
            tracks = read_tracks_json(ep_path)
            if not tracks.get("ok"):
                _fail(job_id, i18n.t("mkvtoolnix no pudo leer el archivo del capítulo {episode}: {error}", episode=episodio,
                                     error=tracks.get("error") or i18n.t("error desconocido")))
                return False
    return True


def _renombrar_si_esta_en_subidas(job_id: int, item_id: int, origen: str | None, nombre: str, conn,
                                  renombrados: list[str], **kw) -> str | None:
    """Renombra en su sitio un archivo que ya está en la carpeta de subidas (los de
    la biblioteca, nunca). Devuelve la ruta con la que seguir, o None si falló
    (el trabajo ya queda fallido)."""
    from .upload_folder import LINKS_LOCK, covers_library, is_within, in_uploads_folder
    from .nomenclature import renombrar_en_subidas
    from .upload_execution import append_upload_log
    from .uploadrr_contract import get_allowed_roots
    from ..database import get_json_state
    from .upload_execution.ciclo_de_vida import ENLACES_SEMBRADOS_SIN_FILA
    # Nothing inside a disc is renamed: its files reference each other by name.
    if not origen or not in_uploads_folder(origen) or disc_folder_root(origen):
        return origen
    # Con la carpeta de subidas abarcando la biblioteca, «en la carpeta de subidas» puede ser el original.
    amplia = covers_library(get_allowed_roots(conn))
    if amplia:
        _fail(job_id, amplia)
        return None
    if os.path.basename(origen) == nombre:
        return origen
    destino = os.path.join(os.path.dirname(origen), nombre)
    with LINKS_LOCK:
        # Si otra subida siembra desde ahí, renombrarlo le quita el fichero a qBittorrent.
        otra = _subida_que_lo_usa(conn, origen, job_id)
        # O una ya borrada cuyo enlace otra subida compartía (enlaces_sembrados_sin_fila), suelto o su pack.
        borrada = otra is None and any(is_within(origen, ruta) for ruta in
                                       get_json_state(conn, ENLACES_SEMBRADOS_SIN_FILA) or [])
        r = None if otra is not None or borrada else renombrar_en_subidas(item_id, origen, destino, conn=conn, **kw)
    if r is None:
        texto = (i18n.t("No se renombra «{file}»: la subida #{job_id} siembra desde ahí. Se enlaza con otro "
                        "nombre.", file=os.path.basename(origen), job_id=otra) if otra is not None else
                 i18n.t("No se renombra «{file}»: una subida borrada de la lista siembra desde ahí. Se enlaza con "
                        "otro nombre.", file=os.path.basename(origen)))
        append_upload_log(job_id, "info", texto, stream="system", conn=conn)
        return origen
    if r.get("status") != "applied":
        _fail(job_id, i18n.t("No se pudo aplicar la nomenclatura: {reason}",
                             reason="; ".join(r.get("errors") or []) or r.get("message") or r.get("status") or ""))
        return None
    renombrados.append(destino)
    append_upload_log(job_id, "info", i18n.t("Renombrado en la carpeta de subidas: «{name}».", name=nombre),
                      stream="system", conn=conn)
    return destino


def _subida_que_lo_usa(conn, ruta: str, job_id: int) -> int | None:
    """La otra subida que siembra (o prepara) desde `ruta`, o desde la carpeta de pack que la contiene, con el mismo
    criterio que el borrado: quitarle el enlace o reescribirlo rompería su torrent."""
    ruta = os.path.normpath(ruta)  # «uploads/./Pack/E01» es de «uploads/Pack»
    fila = conn.execute(
        "SELECT id FROM upload_jobs WHERE (prepared_path = ? OR substr(?, 1, length(prepared_path) + 1) = "
        "prepared_path || '/') AND id != ? AND (status NOT IN ('cancelled', 'failed') OR torrent_subido = 1) LIMIT 1",
        (ruta, ruta, job_id)).fetchone()
    if fila:
        return fila["id"]
    return _por_su_sitio(conn, ruta, job_id)


def _por_su_sitio(conn, ruta: str, job_id: int, *, exacta: bool = False) -> int | None:
    """_subida_que_lo_usa's fallback: the same entry may be recorded through another spelling of its uploads folder
    (an alias), so compare by place. Only rows named like `ruta` or one of its folders are resolved (cheap with many
    jobs); with `exacta`, only the entry itself counts, not a folder holding it."""
    from .upload_folder import is_within, same_place
    nombres = {os.path.basename(ruta)} if exacta else set(os.path.normpath(os.path.abspath(ruta)).split(os.sep))
    aqui = None
    for f in conn.execute(
            "SELECT id, prepared_path FROM upload_jobs WHERE prepared_path IS NOT NULL AND id != ? "
            "AND (status NOT IN ('cancelled', 'failed') OR torrent_subido = 1) ORDER BY id DESC", (job_id,)):
        if os.path.basename(os.path.normpath(f["prepared_path"])) not in nombres:
            continue
        aqui = aqui or same_place(ruta)
        suya = same_place(f["prepared_path"])
        if aqui == suya or (not exacta and is_within(aqui, suya)):
            return f["id"]
    return None


def _lo_preparado(ficheros, is_season: bool) -> str:
    """What the «Preparado para subir» line names: the episodes of a pack, a disc or one file."""
    if is_season:
        return i18n.t("{n} capítulo(s)", n=len(ficheros))
    return i18n.t("el disco") if disc_folder_root(ficheros[0][1]) else i18n.t("el archivo")


def _destino_sin_dueno(conn, destino: str, job_id: int, origenes: list[str]) -> bool:
    """Si en `destino` ya hay algo que no dejó ninguna otra subida con fila (una borrada de la lista, que qBittorrent
    puede seguir sembrando), o que contiene los propios originales: prepararlo lo borraría antes de enlazar."""
    from ..database import get_json_state
    from .upload_execution.ciclo_de_vida import ENLACES_SEMBRADOS_SIN_FILA
    if not os.path.lexists(destino) or any(os.path.abspath(f) == os.path.abspath(destino) for f in origenes):
        return False
    if any(os.path.dirname(os.path.abspath(f)) == os.path.abspath(destino) for f in origenes):
        return True
    if destino in (get_json_state(conn, ENLACES_SEMBRADOS_SIN_FILA) or []):
        return True
    return conn.execute("SELECT 1 FROM upload_jobs WHERE prepared_path = ? AND id != ? LIMIT 1",
                        (destino, job_id)).fetchone() is None


def upload_target(root: str, name: str) -> str:
    """`name` as an entry of `root`. A name comes from a title (the user can write it), already cleaned: one that still
    leaves the folder, or is the folder itself, is an error."""
    if not name or "\x00" in name:
        raise ValueError(f"Nombre no válido para la carpeta de subidas: {name!r}")
    # Check the directory entry, not the file it may link to. The latter can live in the library.
    base = os.path.abspath(root)
    target = os.path.normpath(os.path.join(base, name))
    parent, entry = os.path.split(target)
    if parent != base or entry != name:
        raise ValueError(f"Nombre no válido para la carpeta de subidas: {name!r}")
    # Keep relative roots and aliases exactly as configured for existing jobs.
    return os.path.join(root, entry)


def _probe_folder(destino: str | None) -> str | None:
    """The folder where links and copies for `destino` are tried: the very one it goes to, since a tracker's may be a
    mount of its own. A pack's episode is one level below."""
    from .upload_folder import folder_of, root_of
    where = (folder_of(destino) or folder_of(os.path.dirname(destino))) if destino else None
    return where[1] if where else root_of(destino)


def _links_in(entry: str, origen: str) -> list[str]:
    """The hard links of `origen`, itself aside, that `entry` (a file, or a pack's folder) is or holds."""
    original = os.stat(origen)
    links = ([os.path.join(entry, n) for n in os.listdir(entry)] if os.path.isdir(entry) else
             [entry] if os.path.lexists(entry) else [])
    found = []
    for link in links if original.st_nlink > 1 else []:
        with suppress(FileNotFoundError):  # someone removed it meanwhile
            # By place and not by text: the original itself, reached through an alias, isn't a link of it.
            if os.path.samestat(os.lstat(link), original) and not _same_entry(link, origen):
                found.append(link)
    return found


def _uncertain_upload_at(conn, path: str, job_id: int = 0, *, not_of: tuple[int, str] | None = None) -> int | None:
    """The upload that was cut while being sent and prepared `path`, whatever spelling it recorded: it may be on its
    tracker, and could still be sent to qBittorrent from there. `not_of` (item, tracker) leaves out a chain of retries,
    which the user confirms."""
    from .upload_execution.comun import resultado_incierto
    if not os.path.lexists(path):  # removed since: nothing to keep
        return None
    name = os.path.basename(os.path.normpath(path))
    rows = rows_to_dicts(conn.execute(
        "SELECT id, library_item_id, tracker, status, post_iniciado_at, torrent_subido, prepared_path FROM upload_jobs "
        "WHERE status IN ('cancelled', 'failed') AND prepared_path IS NOT NULL AND id != ?", (job_id,)).fetchall())
    return next((r["id"] for r in rows if os.path.basename(os.path.normpath(r["prepared_path"])) == name
                 and (r["library_item_id"], trackers.id_of(r)) != not_of and resultado_incierto(r)
                 and _same_entry(r["prepared_path"], path)), None)


def _links_to_replace(origen: str, conn, destino: str) -> int:
    """How many hard links of `origen` preparing `destino` (its file, or its pack's folder) would remove first: what
    failed tries left there or in the other trackers' folders, as _paso_preparar does."""
    from .upload_folder import same_place
    try:
        if os.stat(origen).st_nlink == 1:
            return 0
        entries = _left_in_other_folders(conn, destino, [origen])
        if _subida_que_lo_usa(conn, destino, 0) is None and not _destino_sin_dueno(conn, destino, 0, [origen]):
            entries.append(destino)
        # Each one once: a tracker's folder may be an alias of another.
        return len({same_place(link) for e in entries for link in _links_in(e, origen)})
    except OSError:
        return 0


def _left_in_other_folders(conn, destino: str, origenes: list[str]) -> list[str]:
    """What failed tries to other trackers left under the name of `destino` in the other folders: hard links of
    `origenes` that no torrent seeds, but that would keep the originals from being edited. One by one in a pack:
    whatever else its folder holds may be the only copy."""
    from .upload_folder import holds_library_files, is_shared_folder, tracker_folder, uploads_roots
    name = os.path.basename(os.path.normpath(destino))
    folders = [f for r in uploads_roots() for f in (r, *(tracker_folder(r, tk) for tk in trackers.TRACKERS))]
    found = []
    for path in (os.path.join(f, name) for f in folders):
        if not os.path.lexists(path) or os.path.islink(path) or _same_entry(path, destino):
            continue
        if is_shared_folder(path):  # a pack from before with the name of one of these folders
            continue
        if _subida_que_lo_usa(conn, path, 0) is not None or _destino_sin_dueno(conn, path, 0, origenes):
            continue
        if _uncertain_upload_at(conn, path) is not None:
            continue
        # A failed upload that went up in place points at the library's own file.
        if any(_same_entry(o, path) for o in origenes) or holds_library_files(conn, path):
            continue
        found += [link for o in origenes for link in _links_in(path, o)]
    return found


def _clear_other_folders(conn, destino: str, origenes: list[str]) -> None:
    """Removes what _left_in_other_folders finds, and the folder of a pack once empty. With LINKS_LOCK held."""
    from .upload_folder import delete_from_uploads
    name = os.path.basename(os.path.normpath(destino))
    for left in dict.fromkeys(_left_in_other_folders(conn, destino, origenes)):
        delete_from_uploads(left)
        folder = os.path.dirname(left)
        if os.path.basename(folder) == name:
            with suppress(OSError):  # something else is in it, or it is already gone
                os.rmdir(folder)


def _motivo_para_no_tocar(origen: str, conn, destino: str | None = None, *, replaced: int = 0) -> str | None:
    """None si se puede escribir en el original; si no, por qué no. With `destino`, the link is probed in the uploads
    folder it is going to (a retry may reuse another folder than the one a fresh probe would pick)."""
    from .upload_folder import reason_not_to_edit
    motivo = reason_not_to_edit(origen, conn, root=_probe_folder(destino), replaced=replaced)
    if motivo:
        return motivo
    if not (os.access(origen, os.W_OK) and os.access(os.path.dirname(origen), os.W_OK)):
        return i18n.t("no se puede escribir en él")
    return None


def why_tags_stay_unwritten(origen: str, conn, destino: str | None = None) -> dict | None:
    """Why preparing `origen` could not write its track tags, neither in it nor in a reflink copy, as {reason (with what
    to do about it), fix (upload_checks' code)}; None if it could. The same decision _preparar_fichero makes, for the
    checks before queueing. `destino`: the upload_target it would go to, whose own old links don't count."""
    from .settings import leer_ajuste
    from .upload_folder import can_clone, check_link, reason_not_to_edit, root_for, root_of
    root, replaced = _probe_folder(destino), _links_to_replace(origen, conn, destino) if destino else 0
    in_place = bool(destino) and os.path.abspath(origen) == os.path.abspath(destino)  # no room for a copy
    motivo = _motivo_para_no_tocar(origen, conn, destino, replaced=replaced)
    if motivo is None:
        return None
    fix = "file_not_editable"
    if not in_place and can_clone(origen, root=root):
        if not leer_ajuste(conn, "remux_no_reflink_copies"):
            return None
        fix = "reflink_setting"
        remedio = i18n.t("Desactiva «No hacer nunca copias reflink» en Configuración y se escribirá en una copia.")
    elif not (link := check_link(origen, root=root))["ok"]:  # the uploads folder fails: nothing to change in the file
        return {"reason": i18n.t("no se puede comprobar el enlace en la carpeta de subidas ({error})",
                                 error=link["error"]) + ".", "fix": fix}
    elif reason_not_to_edit(origen, conn, root=root, replaced=replaced) is None:
        remedio = i18n.t("Dale a la aplicación permiso de escritura en el archivo y en su carpeta.")
    elif destino and root_of(destino) != root_for(origen) and _left_by_a_failed_try(conn, destino, origen):
        remedio = i18n.t("Borra «{path}», que dejó un intento anterior: se preparará en la carpeta de subidas de su disco.",
                         path=destino)
    elif os.stat(origen).st_nlink - replaced == 1 and link["tipo"] == "simbólico":
        remedio = i18n.t("Pon UPLOADRR_UPLOADS_DIR en el mismo disco que la biblioteca, o añade una carpeta en ese disco "
                         "a UPLOADRR_EXTRA_UPLOADS_DIRS.")
    else:
        remedio = i18n.t("Ponle el idioma con MKVToolNix a una copia y deja esa copia en la biblioteca, o quita antes lo "
                         "que lo comparte.")
    return {"reason": f"{motivo}. {remedio}", "fix": fix}


def _left_by_a_failed_try(conn, destino: str, origen: str) -> bool:
    """Whether what is in `destino` can be deleted without breaking an upload or a torrent."""
    return (os.path.lexists(destino) and _subida_que_lo_usa(conn, destino, 0) is None
            and not _destino_sin_dueno(conn, destino, 0, [origen]))


# Con "true", un fichero compartido nunca se copia por reflink: sus ediciones se omiten.
AJUSTE_SIN_COPIAS_REFLINK = _AJUSTES["remux_no_reflink_copies"].clave


class PreparationCancelled(CouldNotPrepare):
    """La subida se canceló mientras esperaba a que otra soltara este fichero: no se toca."""


def _preparar_fichero(job_id: int, item_id: int, origen: str, destino: str, modo: str, conn, **opciones) -> dict:
    """_preparar_con_turno, con el turno de `origen` (editing_file) desde que se mira hasta que está editado y
    enlazado o clonado. Otra subida del mismo archivo (un capítulo suelto y su pack, p. ej.) espera, y luego lo ve
    como quedó: compartido con esta, así que no lo reescribe."""
    from .mkv_remux import editing_file
    from .upload_execution import append_upload_log

    esperado = False

    def avisar() -> None:
        nonlocal esperado
        esperado = True
        append_upload_log(job_id, "info", i18n.t("«{file}»: otra subida está preparando el mismo archivo; se espera a "
                                                 "que termine.", file=os.path.basename(destino)),
                          stream="system", conn=conn)

    with ExitStack() as turno:
        turno.enter_context(editing_file(origen, on_wait=avisar))
        if esperado and job_was_cancelled(job_id, conn=conn):  # esperar puede ser lo que dura un reordenado
            raise PreparationCancelled(i18n.t("Subida cancelada; se detiene la preparación."))
        return _preparar_con_turno(job_id, item_id, origen, destino, modo, conn, soltar=turno.close, **opciones)


def _preparar_con_turno(job_id: int, item_id: int, origen: str, destino: str, modo: str, conn, *,
                        soltar: Callable[[], None], overrides: dict | None = None, on_progress=None,
                        de_pack: bool = False, nombre_del_titulo: str | None = None,
                        approved: list[int] | None = None,
                        on_edit: Callable[[], None] = lambda: None) -> dict:
    """Pone `origen` en `destino` (carpeta de subidas, ya libre) sin romper nunca
    un torrent que lo siembre.

    - Pistas y título interno se editan en el original si no lo comparte nadie
      (st_nlink == 1). Reordenar uno compartido se omite: sería reescribirlo.
    - Si lo comparte, van a una copia por reflink en `destino`. Sin reflink, con
      el ajuste «No hacer nunca copias reflink» (`remux.no_reflink_copies`), o si
      la edición de la copia falla, se omiten con un aviso y se enlaza tal cual.

    `soltar` cede el turno del original en cuanto hay copia: la copia es solo de
    esta subida, y editarla sin él evita tener dos ficheros cogidos a la vez.

    `nombre_del_titulo`: the name the internal title comes from (the one this job named the file with, or the pack gave
    the episode); None, the item's latest proposal.

    `on_edit` se llama en cuanto se ha escrito en el original: enlazarlo después aún puede fallar.

    Devuelve {metodo, original_editado, pistas (ordered_tracks o None), omitida}.
    Lanza NoSePudoPreparar si falla la edición de las pistas del original.
    """
    from .upload_folder import clone, plain_link
    from .uploadrr_contract import get_allowed_roots
    from .mkv_remux import (apply_remux, build_remux_plan, editing_file, idiomas_elegidos, overrides_al_dia,
                            overrides_cambian, read_tracks_json, refijar_pistas, toca_el_fichero,
                            REMUX_CONFIRMATION_TOKEN)
    from .mkv_title import (apply_internal_title_update, preview_internal_title_update,
                            titulo_actual, MKV_CONFIRMATION_TOKEN)
    from .upload_execution import append_upload_log

    nombre = os.path.basename(destino)
    # Un archivo de la carpeta de subidas que ya está donde va: no se enlaza a sí mismo.
    en_su_sitio = os.path.abspath(origen) == os.path.abspath(destino)

    def log(level: str, texto: str) -> None:
        append_upload_log(job_id, level, i18n.t("«{file}»: {text}", file=nombre, text=texto), stream="system",
                          conn=conn)

    def titulo(ruta: str) -> str | None:
        r = apply_internal_title_update(item_id, apply=True, dry_run=False,
                                        confirmation=MKV_CONFIRMATION_TOKEN, conn=conn, ruta=ruta,
                                        nombre=nombre_del_titulo)
        return None if r.get("status") == "applied" else ("; ".join(r.get("errors") or []) or r.get("status"))

    def fin(hecho: list[str], editado: bool, pistas, omitida, metodo: str | None = None) -> dict:
        if metodo is None and en_su_sitio:
            metodo = i18n.t("sin enlace: ya está en la carpeta de subidas")
        elif metodo is None:
            with editing_file(origen):  # se pudo soltar antes de que fallara la copia
                metodo = plain_link(origen, destino, roots=get_allowed_roots(conn))
        hecho = [*hecho, metodo] if metodo != "reflink" else hecho
        if not editado:
            hecho.append(i18n.t("el original no se ha tocado"))
        log("info", "; ".join(hecho) + ".")
        return {"metodo": metodo, "original_editado": editado, "pistas": pistas, "omitida": omitida}

    if not toca_el_fichero(modo):
        return fin([], False, None, i18n.t("Ninguno"))
    if not origen.lower().endswith(".mkv"):
        return fin([], False, None, i18n.t("no es MKV"))

    if overrides:
        # Uno sin `pista` es de antes de fijarlas, o llegó sin la tabla: no se sabe a cuál se refería.
        if not all(ov.get("pista") for ov in overrides.values() if ov):
            raise CouldNotPrepare(i18n.t(
                "«{file}»: la subida se encoló sin guardar a qué pista corresponde cada nombre o idioma elegido, así "
                "que no se aplican. Abre «Subir» otra vez desde la Biblioteca y revisa «Ver Pistas».",
                file=os.path.basename(origen)))
        leido = read_tracks_json(origen)
        if not leido.get("ok"):  # con los ids de antes, una lectura posterior los aplicaría a otra pista
            raise CouldNotPrepare(i18n.t("«{file}»: no se pudieron reordenar/renombrar las pistas: {reason}",
                                         file=nombre, reason=leido.get("error") or ""))
        overrides = overrides_al_dia(overrides, leido["data"])
        if overrides is None:
            raise CouldNotPrepare(i18n.t(
                "«{file}»: sus pistas ya no son las que se vieron al encolar la subida, así que no se aplican los "
                "nombres e idiomas elegidos. Abre «Subir» otra vez desde la Biblioteca y revisa «Ver Pistas».",
                file=os.path.basename(origen)))

    # An intake original is read-only even when unshared. Its private clone can be reordered.
    private = approved is not None
    motivo = None if private else _motivo_para_no_tocar(origen, conn, destino)
    # Con el idioma elegido para una pista sin idioma: si solo cambia eso, también hay que escribirlo.
    plan = build_remux_plan(item_id, conn=conn, ruta=origen, reordenar=motivo is None,
                            idiomas=idiomas_elegidos(overrides))
    omitida = None
    if plan.get("status") == "blocked":
        omitida = i18n.t("no se leyeron las pistas")
        log("warning", i18n.t("no se tocan las pistas: {errors}", errors="; ".join(plan.get("errors") or [])))
    if private and plan.get("status") not in ("ready", "warning"):
        raise IntakeEditFailed(i18n.t("no se leyeron las pistas"))
    if plan.get("reorden_omitido"):
        log("warning", i18n.t("no se reordenan las pistas: el original {reason}, y reordenar lo reescribe entero.",
                              reason=motivo))
    pistas = plan.get("ordered_tracks") or None
    # Ya con los nombres automáticos (los pudo poner otra subida), lo elegido a mano sigue pendiente.
    pistas_en_copia = plan.get("status") == "ready" or overrides_cambian(plan, overrides, modo)

    def sigue_dentro() -> None:
        """Right before writing the original: its folder may have changed since it was checked."""
        if _fuera_de_raices(origen, conn):
            raise CouldNotPrepare(i18n.t("El archivo está fuera de los allowed_roots configurados: {path}", path=origen))

    editado, hecho = False, []
    if pistas_en_copia and not private and motivo is None:
        sigue_dentro()
        r = apply_remux(item_id, apply=True, dry_run=False, confirmation=REMUX_CONFIRMATION_TOKEN,
                        overrides=overrides, conn=conn, on_progress=on_progress, ruta=origen)
        if r.get("status") != "applied":
            if r.get("status") == "error":  # one of its writes may have been done before the one that failed
                on_edit()
            raise CouldNotPrepare(i18n.t("«{file}»: no se pudieron reordenar/renombrar las pistas: {reason}",
                                         file=nombre,
                                         reason="; ".join(r.get("errors") or []) or r.get("status") or ""))
        editado = bool(r.get("escrito"))
        pistas = r.get("ordered_tracks") or pistas
        pistas_en_copia = False
        if editado:
            on_edit()
            hecho.append(i18n.t("pistas editadas en el original, que no comparte nadie"))
            if overrides and not de_pack:  # los de un pack no se guardan: se sacan de cada capítulo
                leido = read_tracks_json(origen)
                if leido.get("ok"):
                    _write_snapshot(job_id, "remux_overrides_json",
                                    refijar_pistas(overrides, pistas or [], leido["data"]), conn=conn)

    # The title is eMuwarez's name, whatever the file is called.
    deseado = preview_internal_title_update(
        item_id, conn=conn, ruta=destino, nombre=nombre_del_titulo).get("internal_mkv_title")
    titulo_en_copia = bool(deseado) and titulo_actual(origen) != deseado
    if titulo_en_copia and not private and motivo is None:
        sigue_dentro()
        fallo = titulo(origen)
        if fallo:
            log("warning", i18n.t("no se pudo poner el título interno: {error}", error=fallo))
        else:
            editado = True
            on_edit()
            hecho.append(i18n.t("título interno puesto en el archivo, que no comparte nadie"))
        titulo_en_copia = False

    en_copia = [q for q, falta in ((i18n.t("los nombres de las pistas"), pistas_en_copia),
                                   (i18n.t("el título interno"), titulo_en_copia)) if falta]
    if not en_copia:
        return fin(hecho, editado, pistas, omitida)

    def sin_copia(por_que: str, corto: str) -> dict:
        log("warning", i18n.t("{reason}: se omite {what}.", reason=por_que, what=i18n.t(" y ").join(en_copia)))
        # Si las pistas iban en la copia y no llegan, la tabla no puede prometerlas.
        return fin(hecho, editado, None if pistas_en_copia else pistas,
                   corto if pistas_en_copia else omitida)

    if private and en_su_sitio:
        raise IntakeEditFailed
    if en_su_sitio:
        return sin_copia(i18n.t("no cabe una copia donde ya está el archivo"), i18n.t("sin copia"))
    from .settings import leer_ajuste
    if leer_ajuste(conn, "remux_no_reflink_copies"):
        if private:
            raise IntakeEditFailed
        return sin_copia(i18n.t("el original {reason}, y el ajuste «No hacer nunca copias reflink» está activado",
                                reason=motivo), i18n.t("sin reflink por el ajuste"))
    try:
        if private:
            clone(origen, destino, approved=approved, roots=get_allowed_roots(conn))
        else:
            clone(origen, destino, roots=get_allowed_roots(conn))
    except OSError as e:
        if private:
            raise IntakeEditFailed from e
        return sin_copia(i18n.t("sin reflink en este sistema de ficheros ({error})", error=e.strerror or e),
                         i18n.t("sin reflink"))
    soltar()

    private_copy = None
    try:
        if private:
            private_copy = os.lstat(destino)
            _private_identity(destino, approved)
        fallo = None
        if pistas_en_copia:
            r = apply_remux(item_id, apply=True, dry_run=False, confirmation=REMUX_CONFIRMATION_TOKEN,
                            overrides=overrides, conn=conn, on_progress=on_progress,
                            ruta=destino, reordenar=private)
            if r.get("status") == "applied":
                pistas = r.get("ordered_tracks") or pistas
                if private:
                    # Reordering can replace the temporary file with its own complete output.
                    private_copy = os.lstat(destino)
            else:
                fallo = "; ".join(r.get("errors") or []) or r.get("status")
        if not fallo and titulo_en_copia:
            if private:
                _private_identity(destino, approved)
            fallo = titulo(destino)
        if fallo:
            if private:
                raise IntakeEditFailed
            os.unlink(destino)
            return sin_copia(i18n.t("falló la edición de la copia ({error}) y se borra", error=fallo),
                             i18n.t("falló la edición"))
        result = fin([*hecho, i18n.t("copia por reflink con {what}", what=i18n.t(" y ").join(en_copia))],
                     editado, pistas, omitida, metodo="reflink")
        if private:
            result["intake_copy"] = _private_identity(destino, approved)
        return result
    except Exception:
        if private_copy is not None:
            _discard_intake_copy(destino, private_copy, approved)
        raise


def _discard_intake_copy(path: str, owned: os.stat_result, approved: list[int]) -> None:
    """Discard only the staging file made by this preparation; never delete a reused upload."""
    import stat
    try:
        st = os.lstat(path)
        if (os.path.samestat(st, owned) and stat.S_ISREG(st.st_mode)
                and [st.st_dev, st.st_ino] != approved[:2]):
            os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError:
        logger.warning("No se pudo borrar la copia descartada de la carpeta de entrada", exc_info=True)


def _private_identity(path: str, approved: list[int]) -> list[int]:
    """Only a regular, unshared file distinct from the intake original can be edited."""
    import stat
    from .intake_folder import _fingerprint
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise IntakeEditFailed from exc
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or [st.st_dev, st.st_ino] == approved[:2]:
        raise IntakeEditFailed
    return _fingerprint(st)


def _huella_de(ruta: str) -> dict | None:
    """Lo que identifica el contenido de un fichero sin leerlo: tamaño, fecha de modificación e inodo.
    None si no se puede leer. Si el original lo sustituye otro fichero con el mismo nombre (una mejora de
    Radarr/Sonarr, por ejemplo), alguno de los tres cambia."""
    try:
        st = os.stat(ruta)
    except (OSError, TypeError):
        return None
    return {"tamano": st.st_size, "mtime_ns": st.st_mtime_ns, "inodo": st.st_ino}


def original_cambiado(conn, job: dict) -> bool:
    """Si los originales de la biblioteca ya no son los que se prepararon para `job`: uno sustituido (otra huella) o, en
    un pack, un capítulo de más o de menos. Sin huellas apuntadas (una subida de antes de noviembre de 2026), no se
    sabe y no cuenta."""
    from .path_mapping import resolve_local_path
    try:
        huellas = json.loads(job.get("huellas_preparacion_json") or "null")
    except ValueError:
        return False
    if not isinstance(huellas, dict) or not job.get("library_item_id"):
        return False
    rutas = [r for (r,) in conn.execute(
        "SELECT path FROM library_items WHERE path IS NOT NULL AND ((id = ? AND item_type != 'season') "
        "OR (parent_id = ? AND item_type = 'episode'))", (job["library_item_id"], job["library_item_id"]))]
    actuales = [_huella_de(resolve_local_path(r, conn=conn) or r) for r in rutas]
    if any(h is None for h in huellas.values()):
        return True
    # Con repeticiones: dos capítulos pueden ser el mismo inodo, y sustituir uno no tiene que pasar por igual.
    return sorted(sorted((h or {}).items()) for h in actuales) != sorted(sorted(h.items()) for h in huellas.values())


def _library_files(conn, item_id: int) -> list[tuple[int, str]]:
    """(id, path here) of `item_id`'s library files: a movie's or episode's own, or a season's episodes."""
    from .path_mapping import get_path_mappings, resolve_local_path
    mappings = get_path_mappings(conn)  # read once, not per episode
    return [(i, resolve_local_path(p, mappings=mappings) or p) for i, p in conn.execute(
        "SELECT id, path FROM library_items WHERE path IS NOT NULL AND path != '' AND ((id = ? AND item_type != "
        "'season') OR (parent_id = ? AND item_type = 'episode'))", (item_id, item_id))]


def pack_names_missing(conn, season_id: int, folder: str) -> list[str]:
    """The library episodes of `season_id` that a copy from `folder` (a pack made elsewhere) wouldn't find there: it
    finds each by its library name, else its SxxEyy (_con_nombres_de_la_fuente), so a file named otherwise is missing,
    and so is one with no SxxEyy at all, even with a file of its very name there (nothing would tell two episodes of
    one size apart)."""
    named = _con_nombres_de_la_fuente(folder, [(i, f, os.path.basename(f)) for i, f in _library_files(conn, season_id)],
                                      True)
    return [n for _i, _f, n in named if not _EPISODIO.search(n) or not os.path.isfile(os.path.join(folder, n))]


def library_fingerprints(conn, item_id: int, prepared: str, is_season: bool, *,
                         linked: bool = False) -> tuple[str | None, list[str]]:
    """(`huellas_preparacion_json` for `prepared` (a movie's file or disc, or a season's folder) made from `item_id`'s
    library files as they are now, keyed by their names in `prepared` like a preparation keys them, so
    `original_cambiado` sees the library replace them later, or None if one can't be read; the names whose library
    file is not what `prepared` holds now). `prepared` is content seeded elsewhere (an upload made outside eMuwarr):
    a library file that is no longer that content (another size, or for a full disc not one of its streams) means the
    library was replaced after it was matched, and fingerprints taken now would describe the new release. `linked`:
    it was matched as the library's very file (its path, or a hardlink), so only that same file still is; otherwise
    another file of the same size is (a copy matched by size, which the report left to review). With no library file
    left at all for `item_id`, `prepared`'s own name differs: there is nothing to tell a later replacement by."""
    named = _con_nombres_de_la_fuente(prepared, [(i, f, os.path.basename(f)) for i, f in _library_files(conn, item_id)],
                                      is_season)
    if not named:
        return None, [os.path.basename(prepared.rstrip("/\\")) or prepared]
    prints: dict[str, dict | None] = {}
    differs: list[str] = []
    for _i, f, n in named:
        prints[n] = _huella_de(f)
        seeded = os.path.join(prepared, n) if is_season else prepared
        if os.path.isdir(seeded):  # a full disc: the library's file is one of its streams
            try:
                same = os.path.commonpath([os.path.realpath(f), os.path.realpath(seeded)]) == os.path.realpath(seeded)
            except ValueError:
                same = False
        else:
            try:
                same = os.path.samefile(f, seeded)
            except OSError:
                same = False
            if not same and not linked:
                mine = _huella_de(seeded)
                same = bool(mine and prints[n] and mine["tamano"] == prints[n]["tamano"])
        if not same:
            differs.append(n)
    return (json.dumps(prints) if prints and all(prints.values()) else None), differs


def _library_groups(conn, item_id: int) -> list[str]:
    """The release groups of the files the library has now for `item_id` (a movie, or a season's episodes)."""
    rows = conn.execute(
        "SELECT DISTINCT release_group FROM library_items WHERE release_group IS NOT NULL AND release_group != '' "
        "AND ((id = ? AND item_type != 'season') OR (parent_id = ? AND item_type = 'episode'))", (item_id, item_id))
    return sorted({r[0].strip() for r in rows if r[0].strip()}, key=str.casefold)


def copy_source_changed_reason(conn, source: dict) -> str | None:
    """Why «Subir también a…» can't copy `source` (a completed upload) any more because the library replaced its
    original since it was prepared (`original_cambiado`), or None. A copy only uploads that same seeding file, but the
    checks and the name are read from the library: with another release there they would describe a different file.
    Says which group the library has now and which one went up, when both are known and differ."""
    if not original_cambiado(conn, source):
        return None
    try:
        uploaded = (json.loads(source.get("nomenclature_snapshot_json") or "{}") or {}).get("release_tag")
    except ValueError:
        uploaded = None
    uploaded = str(uploaded or "").strip()
    now = _library_groups(conn, source["library_item_id"])
    if uploaded and now and uploaded.casefold() not in {g.casefold() for g in now}:
        return i18n.t("La biblioteca ya no tiene el release de la subida #{job_id}: ahora es de {now} y se subió el de "
                      "{before}. «Subir también a…» solo sube ese mismo fichero; para subir el de ahora, créala como "
                      "una subida nueva.", job_id=source["id"], now=", ".join(now), before=uploaded)
    return i18n.t("La biblioteca tiene otro archivo desde la subida #{job_id}. «Subir también a…» solo sube ese mismo "
                  "fichero; para subir el de ahora, créala como una subida nueva.", job_id=source["id"])


def _copy_no_longer_valid(job_id: int) -> bool:
    """Fails a «Subir también a…» job (`copia_de_job_id`) whose source's original changed in the library, before it
    waits for a slot or checks anything (copy_source_changed_reason). True if it failed it."""
    from ..database import db
    from .upload_execution import get_upload_job
    with db() as conn:
        job = get_upload_job(job_id, conn=conn)
        source = get_upload_job(job["copia_de_job_id"], conn=conn) if job and job.get("copia_de_job_id") else None
        reason = copy_source_changed_reason(conn, source) if source and source.get("library_item_id") else None
    if reason:
        _fail(job_id, reason)
    return bool(reason)


def _motivo_no_reutilizable(job: dict, destino: str, ficheros: list, is_season: bool, conn) -> tuple[dict | None, str | None]:
    """(subida anterior, None) si la preparación de los ficheros que dejó la subida de la que
    este trabajo es reintento sigue valiendo; (None, motivo) si no.

    Vale si: la anterior se paró con la preparación hecha (upload_steps.resume_from), la
    preparó en este mismo sitio de la carpeta de subidas, y lo que debía haber en él sigue
    ahí. Cualquier duda es un «no»: rehacer es lo de siempre, reutilizar mal es subir otra cosa."""
    from .upload_execution import get_upload_job
    anterior_id = job.get("retry_of_job_id")
    anterior = get_upload_job(anterior_id, conn=conn) if anterior_id else None
    if not anterior:
        return None, i18n.t("la subida anterior ya no existe")
    if resume_from(anterior.get("status"), anterior.get("etapa_parada")) is None:
        return None, i18n.t("la subida anterior no llegó a terminar la preparación de los ficheros")
    motivo = _motivo_preparacion_cambiada(anterior, destino, ficheros, is_season)
    if not motivo and job.get("id") and _title_changed(conn, anterior["id"], job["id"]):
        motivo = i18n.t("el título ha cambiado")  # the MKV's internal title carries it
    return (None, motivo) if motivo else (anterior, None)


def _motivo_preparacion_cambiada(anterior: dict, destino: str, ficheros: list, is_season: bool, *,
                                 sin_huellas_vale: bool = False) -> str | None:
    """None si lo que `anterior` dejó preparado en `destino` sigue siendo lo que hay que subir; si no, por qué no.

    `sin_huellas_vale`: una subida de antes de que se apuntaran las huellas (noviembre de 2026) vale igual si su
    fichero sigue ahí. Solo para «Subir también a…», que ya comprobó en qBittorrent que ese fichero es el que siembra
    entero, y donde Uploadrr compara el torrent del otro tracker con él antes de subir nada."""
    from .upload_folder import same_place
    if not anterior.get("prepared_path") or same_place(anterior["prepared_path"]) != same_place(destino):
        return i18n.t("el nombre o el sitio en la carpeta de subidas ha cambiado")
    if not anterior.get("remux_snapshot_json") and not sin_huellas_vale:
        return i18n.t("no quedó apuntado qué pistas se prepararon")
    # El nombre no basta: si la biblioteca sustituyó el original, lo preparado es del anterior.
    try:
        huellas = json.loads(anterior.get("huellas_preparacion_json") or "null")
    except ValueError:
        huellas = None
    if not isinstance(huellas, dict) and not sin_huellas_vale:
        return i18n.t("no quedó apuntada la huella de los originales con que se preparó")
    for _i, origen, nombre in ficheros if isinstance(huellas, dict) else ():
        if huellas.get(nombre) is None or huellas.get(nombre) != _huella_de(origen):
            return i18n.t("el original de «{name}» ha cambiado desde que se preparó", name=nombre)
    if is_season:
        faltan = [n for _i, _f, n in ficheros if not os.path.isfile(os.path.join(destino, n))]
        if not os.path.isdir(destino) or faltan:
            return i18n.t("faltan ficheros en la carpeta del pack")
    elif ficheros and (disc := disc_folder_root(ficheros[0][1])):
        from .full_disc import prepared_matches
        if not prepared_matches(destino, disc):
            return i18n.t("el disco de la carpeta de subidas ya no es el de la biblioteca")
    elif not os.path.isfile(destino):
        return i18n.t("el fichero ya no está en la carpeta de subidas")
    return None


_EPISODIO = re.compile(r"S\d+E\d+(?:-?E\d+)*", re.IGNORECASE)
# What goes beside an episode in a pack and is never the episode itself.
_ACOMPANANTES = frozenset({".nfo", ".srt", ".sub", ".idx", ".ass", ".ssa", ".vtt", ".sup", ".txt", ".jpg", ".jpeg",
                           ".png", ".sfv", ".md5", ".url", ".torrent", ".part", ".!qb"})


def _con_nombres_de_la_fuente(destino: str, ficheros: list, is_season: bool) -> list:
    """`ficheros` con los nombres que ya tienen en `destino` (lo preparado por la subida de origen): un capítulo por el
    nombre de su fichero de la biblioteca si ese mismo está allí, si no por su SxxEyy. El que no se encuentra conserva
    el suyo y la comprobación de la preparación dice que falta."""
    if not is_season:
        return [(i, f, os.path.basename(destino)) for i, f, _n in ficheros]
    try:
        presentes = sorted(n for n in os.listdir(destino) if os.path.isfile(os.path.join(destino, n))
                           and os.path.splitext(n)[1].lower() not in _ACOMPANANTES)
    except OSError:
        return ficheros
    # A .nfo or .srt with the same SxxEyy (an adopted pack is qBittorrent's folder as it is) never takes the
    # episode's place, and a known video wins over a file of another extension (.mpg, .vob…), which still counts alone.
    por_capitulo: dict[str, str] = {}
    for n in presentes:
        if not (m := _EPISODIO.search(n)):
            continue
        clave = m.group(0).upper()
        if clave not in por_capitulo or (os.path.splitext(n)[1].lower() in VIDEO_EXTENSIONS) >= (
                os.path.splitext(por_capitulo[clave])[1].lower() in VIDEO_EXTENSIONS):
            por_capitulo[clave] = n
    nombres = set(presentes)

    def nombre(f: str, n: str) -> str:
        # The library file's very name there (its .mpg beside another .mkv of that SxxEyy) is that one, whatever name
        # the caller asks with (a copy asks with its own nomenclature, the checks with the library's).
        if _EPISODIO.search(os.path.basename(f)) and os.path.basename(f) in nombres:
            return os.path.basename(f)
        m = _EPISODIO.search(n)
        return por_capitulo.get(m.group(0).upper(), n) if m else n
    return [(i, f, nombre(f, n)) for i, f, n in ficheros]


def _preparada_para_otro_tracker(conn, ruta: str, t: "_Trabajo") -> dict | None:
    """La subida del mismo contenido a otro tracker que ya dejó `ruta` preparada y la siembra, si todas las que usan
    `ruta` son de esas. Es la que esta reutiliza: mismo fichero, mismas piezas, y nadie lo rehace (le rompería el
    torrent). Una del mismo tracker, de otro elemento o aún en marcha no vale: entonces manda la regla de siempre
    (_subida_que_lo_usa)."""
    condicion, parametros = _condicion_activa()
    filas = rows_to_dicts(conn.execute(
        f"SELECT *, {condicion} AS viva FROM upload_jobs WHERE prepared_path = ? AND id != ? "
        "AND (status NOT IN ('cancelled', 'failed') OR torrent_subido = 1) ORDER BY id DESC",
        (*parametros, ruta, t.job_id)).fetchall())
    if not filas:  # recorded through another spelling of the same uploads folder (an alias)
        from .upload_folder import same_place
        filas = [f for f in rows_to_dicts(conn.execute(
            f"SELECT *, {condicion} AS viva FROM upload_jobs WHERE prepared_path IS NOT NULL AND id != ? "
            "AND (status NOT IN ('cancelled', 'failed') OR torrent_subido = 1) ORDER BY id DESC",
            (*parametros, t.job_id)).fetchall())
            if os.path.basename(os.path.normpath(f["prepared_path"])) == os.path.basename(os.path.normpath(ruta))
            and same_place(f["prepared_path"]) == same_place(ruta)]
    mio = trackers.id_of(t.job)
    if not filas or any(f["library_item_id"] != t.item_id or trackers.id_of(f) == mio
                        or f["viva"] or not (f["status"] == "completed" or f["torrent_subido"]) for f in filas):
        return None
    return filas[0]


def _enlazar_en_su_carpeta(t: "_Trabajo") -> int | None:
    """Links in this tracker's folder what another tracker's upload seeds (`t.destino_uploadrr`), or leaves that shared
    path as this job's when it can't. Returns the upload that already uses the name there, with nothing done.
    Called with LINKS_LOCK held."""
    from .upload_execution import append_upload_log
    from .upload_folder import (folder_of, holds_library_files, is_shared_folder, link_tree, same_content,
                                tracker_folder)
    origen, copia_de = t.destino_uploadrr, t.job.get("copia_de_job_id")
    donde = folder_of(origen)
    # Copies of an upload made outside eMuwarr go up from where qBittorrent has it.
    if donde is None or (copia_de and adopted_ancestor_id(t.conn, copia_de) is not None):
        return None
    destino = os.path.join(tracker_folder(donde[0], t.job.get("tracker")), os.path.basename(os.path.normpath(origen)))
    if _same_entry(destino, origen):
        return None
    if (usada := _used_by_this_tracker(t, destino)) is not None:
        return usada

    def apuntar(ruta: str) -> None:
        t.conn.execute("UPDATE upload_jobs SET prepared_path = ?, updated_at = ? WHERE id = ?",
                       (ruta, _now_iso(), t.job_id))
        t.conn.commit()
        t.destino_uploadrr = ruta
    # Never over a folder other uploads share, nor what has no owner (a deleted upload may still seed it), is the
    # library's (a failed attempt that went up in place points at it) or was cut while being sent (it may be up).
    if any(_same_entry(f, destino) or os.path.dirname(os.path.abspath(f)) == os.path.abspath(destino)
           for _i, f, _n in t.ficheros if f) \
            or is_shared_folder(destino) or holds_library_files(t.conn, destino) \
            or _destino_sin_dueno(t.conn, destino, t.job_id, []) \
            or (not same_content(origen, destino) and _uncertain_upload_at(t.conn, destino, t.job_id) is not None):
        return None
    apuntar(destino)  # before it exists, like any other path
    if not link_tree(origen, destino):
        apuntar(origen)
        append_upload_log(t.job_id, "warning", i18n.t(
            "No se pudo enlazar «{file}» en la carpeta de {tracker}: se siembra desde la de la otra subida.",
            file=os.path.basename(origen), tracker=trackers.obtener(trackers.id_of(t.job)).nombre),
            stream="system", conn=t.conn)
    return None


def _not_redone(otra: dict, destino: str, motivo: str) -> str:
    """Why what another tracker's upload (`otra`) prepared in `destino` can be neither shared nor redone."""
    return i18n.t("«{file}» ya está preparado para la subida #{job_id} ({tracker}), pero {reason}: no se rehace para no "
                  "romper ese torrent.", file=os.path.basename(destino), job_id=otra["id"],
                  tracker=trackers.obtener(trackers.id_of(otra)).nombre, reason=motivo)


def shared_preparation(conn, destino: str, item_id: int, tracker: str, ficheros: list, *, idiomas: dict | None = None,
                       is_season: bool = False) -> tuple[bool, str | None]:
    """(whether an upload of this item to `tracker` would share what another tracker's left in `destino`, as
    _paso_preparar decides; why it can't go if so). Nothing is written then, neither in the original nor in that file:
    its own audio tags are the ones uploaded, so they must all be there and be the ones wanted (`idiomas`, chosen by
    position, and what the originals say). `ficheros` as in _Trabajo."""
    from .mkv_remux import idiomas_de_las_pistas
    from .upload_folder import folder_of, tracker_folder
    job = _Trabajo(job_id=0, conn=conn, job={"tracker": tracker}, item={}, item_id=item_id, is_season=is_season,
                   overrides=None, season_overrides={})
    other = _preparada_para_otro_tracker(conn, destino, job)
    if other is None:
        return False, None
    if where := folder_of(destino):
        own = os.path.join(tracker_folder(where[0], tracker), os.path.basename(os.path.normpath(destino)))
        if _used_by_this_tracker(job, own) is not None:  # it already went to this tracker: the job refuses
            return False, None
    if changed := _motivo_preparacion_cambiada(other, destino, ficheros, is_season):
        return True, _not_redone(other, destino, changed)
    if untagged := _sin_idioma_preparado(destino):
        return True, _untagged_seeded(untagged, other["id"])
    for _i, original, nombre in ficheros:
        named = (idiomas_de_las_pistas(original, overrides=_overrides_de_pack(original, {"idiomas": idiomas}))
                 if is_season else idiomas_de_las_pistas(original, idiomas=idiomas))
        # A tag the original has is never rewritten, even if the track's name says more («Latino» on a `spa` one).
        tags = idiomas_de_las_pistas(original, only_tags=True)
        wanted = [name if tag == "UND" else tag for tag, name in zip(tags or [], named or [])]
        there = idiomas_de_las_pistas(os.path.join(destino, nombre) if is_season else destino, only_tags=True)
        # Sorted: preparing may have put the tracks in another order. An unknown one is asked for by its own check.
        if wanted and there and "UND" not in wanted and sorted(wanted) != sorted(there):
            return True, i18n.t("«{file}» ya está preparado para la subida #{job_id} con el audio en {there}, no en "
                                "{wanted}, y retocarlo rompería ese torrent. Elige los mismos idiomas.",
                                file=nombre, job_id=other["id"], there=" / ".join(there), wanted=" / ".join(wanted))
    return True, None


def _reutilizar_de_otro_tracker(t: "_Trabajo", otra: dict, motivo: str | None) -> bool:
    """Reutiliza lo que dejó preparado la subida a otro tracker (`otra`) y lanza Uploadrr con `--resume`: las
    capturas y el BASE.torrent de su `tmp/<nombre>` valen para este tracker también (si ya no está, se hace con el torrent
    de la otra: upload_execution.consultas.base_desde_para). Si lo preparado ya no vale (`motivo`), falla: rehacerlo
    rompería el torrent que siembra la otra."""
    from .upload_execution import append_upload_log, update_phase_progress
    job_id, conn = t.job_id, t.conn
    nombre_otro = trackers.obtener(trackers.id_of(otra)).nombre
    if motivo:
        _fail(job_id, _not_redone(otra, t.destino_uploadrr, motivo))
        return False
    # El tracker de la otra no se hereda: aquí se sube a este. Capturas y torrent, sí.
    pasos = json.dumps([p for p in read_substeps(otra.get("pasos_uploadrr_json")) if p in REUSABLE_SUBSTEPS])
    conn.execute("UPDATE upload_jobs SET remux_snapshot_json = ?, huellas_preparacion_json = ?, "
                 "reanuda_uploadrr = 1, pasos_uploadrr_json = ? WHERE id = ?",
                 (otra["remux_snapshot_json"], otra["huellas_preparacion_json"], pasos, job_id))
    conn.commit()
    update_phase_progress(job_id, "remux", 100)
    append_upload_log(job_id, "info",
                      i18n.t("Se reutiliza la preparación de la subida #{job_id} ({tracker}): «{file}» es el mismo "
                             "fichero, así que el torrent tendrá las mismas piezas. Uploadrr reutilizará sus "
                             "capturas y su torrent si siguen ahí.", job_id=otra["id"], tracker=nombre_otro,
                             file=os.path.basename(t.destino_uploadrr)),
                      stream="system", conn=conn)
    t.preparada = {"status": "ready", "metodos": [i18n.t("reutilizada")]}
    t.que = _lo_preparado(t.ficheros, t.is_season)
    return True


@dataclass
class _Trabajo:
    """Lo que los pasos de la preparación se pasan de uno a otro."""
    job_id: int
    conn: Any
    job: dict
    item: dict
    item_id: int
    is_season: bool
    overrides: dict | None
    season_overrides: dict
    # Lo deja el paso de nomenclatura: (id del elemento, ruta de origen, nombre en la carpeta de subidas) por
    # fichero.
    ficheros: list[tuple[int, str, str]] = field(default_factory=list)
    renombrados: list[str] = field(default_factory=list)
    original_escrito: bool = False            # algún original, aunque la preparación fallara después
    arr_avisado: bool = False                 # _releer_en_arr
    plan_pack: dict | None = None
    plan_nombre: dict | None = None
    # The pack's folder in the uploads folder (None: named after the pack's title) and, for its episodes' internal
    # titles, the eMuwarez name of each one.
    carpeta: str | None = None
    # The folder (an uploads folder or a tracker's one in it) where the upload this one retries left it prepared,
    # spelled as configured: the paths of an upload are compared as text.
    raiz: str | None = None
    # What an upload to another tracker seeds and this one links in its own tracker's folder.
    compartida: str | None = None
    # The title of a job that isn't queued yet (planned_preparation), as _torrent_title gives it.
    titulo_previsto: tuple[str | None, list | None] | None = None
    titulos: dict[int, str] = field(default_factory=dict)
    # Lo deja el paso de preparación, para el resumen y la relectura en Radarr/Sonarr.
    resultados: list[dict] = field(default_factory=list)
    preparada: dict | None = None
    que: str = ""
    destino_uploadrr: str = ""
    # La plaza de "Subidas en paralelo" pasa al hilo de Uploadrr en cuanto arranca.
    puerta_traspasada: bool = False


class IntakeRejected(Exception):
    """The approved intake file can no longer be verified: the preparation stops and the job fails."""


class IntakeEditFailed(IntakeRejected):
    """The configured edits cannot safely be applied to a private copy."""


def _intake_failure_message(exc: IntakeRejected) -> str:
    from .intake_folder import approval_error, edit_error
    return (texto_de_error(exc) or edit_error()) if isinstance(exc, IntakeEditFailed) else approval_error()


def _verify_intake(t: _Trabajo, *, source: str | None = None, prepared: str | None = None) -> None:
    from .intake_folder import approval_valid
    if not approval_valid(t.conn, t.job, source=source, prepared=prepared):
        raise IntakeRejected


def _cargar_trabajo(job_id: int, conn) -> _Trabajo | None:
    """El trabajo y su elemento, o None si no hay nada que preparar (ya
    apuntado como fallo si hacía falta)."""
    from .upload_execution import get_upload_job
    job = get_upload_job(job_id, conn=conn)
    if not job or job.get("status") != "queued":
        return None  # cancelada justo al tocarle plaza, o el job ya no existe
    item_id = job.get("library_item_id")
    if not item_id and job["intake_approval"] != "manual":
        raise IntakeRejected
    if not item_id:
        _fail(job_id, i18n.t("El job no tiene un elemento de biblioteca asociado."))
        return None
    item = row_to_dict(conn.execute("SELECT * FROM library_items WHERE id = ?", (item_id,)).fetchone())
    if not item:
        if job["intake_approval"] != "manual":
            raise IntakeRejected
        _fail(job_id, i18n.t("El elemento ya no existe en la biblioteca."))
        return None
    return _Trabajo(
        job_id=job_id, conn=conn, job=job, item=item, item_id=item_id,
        is_season=item.get("item_type") == "season",
        overrides=json.loads(job["remux_overrides_json"]) if job.get("remux_overrides_json") else None,
        season_overrides=json.loads(job["season_overrides_json"]) if job.get("season_overrides_json") else {},
    )


def _paso_comprobar(t: _Trabajo) -> bool:
    """Verificación presubida: que el fichero se lee (accesible, MediaInfo,
    mkvtoolnix) y los requisitos que no dependen de que ya esté renombrado
    (ruta y config de Uploadrr, claves de eMuwarez/TMDb, nomenclatura
    bloqueada). Va primero para que una config mala falle antes de gastar
    tiempo en nomenclatura y pistas."""
    from .upload_execution import append_upload_log
    from .mkv_remux import check_mkvmerge_available, read_tracks_json
    from .media_info_service import mediainfo_available, read_media_info_summary
    from .path_mapping import resolve_local_path, ruta_de_lectura
    from .uploadrr_contract import DISC_IMAGE, motivo_formato_no_subible

    job_id, conn = t.job_id, t.conn
    append_upload_log(job_id, "info", i18n.t("Comprobando integridad del archivo…"), stream="system", conn=conn)
    if t.is_season:
        if not _check_season_integrity(job_id, t.item_id, conn=conn):
            return False
    else:
        # Cuál de las dos rutas se lee: path_mapping.py::ruta_de_lectura.
        candidate_path = ruta_de_lectura(t.item)
        local_path = resolve_local_path(candidate_path) or candidate_path
        if not local_path or not os.path.isfile(local_path):
            _fail(job_id, i18n.t("El archivo no es accesible: {path}",
                                 path=local_path or candidate_path or i18n.t("(sin ruta)")))
            return False
        if _fuera_de_raices(local_path, conn):
            _fail(job_id, i18n.t("El archivo está fuera de los allowed_roots configurados: {path}", path=local_path))
            return False
        if motivo := motivo_formato_no_subible(local_path):
            _fail(job_id, motivo)
            return False
        # MediaInfo can't see a Blu-ray ISO's tracks: BDInfo reads them at upload time and says so if it can't.
        if mediainfo_available() and not local_path.lower().endswith(DISC_IMAGE):
            # The stored path: read_media_info_summary maps it itself, and mapping local_path again would miss the file.
            info = read_media_info_summary(candidate_path)
            if not info:
                _fail(job_id, i18n.t("MediaInfo no pudo leer el fichero (posible corrupción)."))
                return False
        if local_path.lower().endswith(".mkv") and check_mkvmerge_available().get("available"):
            tracks = read_tracks_json(local_path)
            if not tracks.get("ok"):
                _fail(job_id, i18n.t("mkvtoolnix no pudo leer el fichero: {error}",
                                     error=tracks.get("error") or i18n.t("error desconocido")))
                return False

    append_upload_log(job_id, "info", i18n.t("Comprobando configuración y requisitos previos…"), stream="system",
                      conn=conn)
    return _check_generic_upload_preconditions(job_id, t.item_id, t.is_season, conn=conn)


def _sin_tipo_en_su_tracker(t: _Trabajo, formato) -> bool:
    """Falla el trabajo, antes de preparar nada, si su tracker no tiene el tipo de esta copia."""
    from .uploadrr_contract import motivo_sin_tipo
    motivo = motivo_sin_tipo(trackers.id_of(t.job), formato)
    if motivo:
        _fail(t.job_id, motivo)
    return bool(motivo)


def _paso_nombre(t: _Trabajo) -> bool:
    """Nomenclatura: el nombre de eMuwarez de cada fichero, que es el título del torrent, y el que lleva en la
    carpeta de subidas (_uploads_folder_names). Uno de la
    biblioteca no se renombra (lo lleva su enlace en la carpeta de subidas);
    uno que ya está en ella, sí, en su sitio."""
    from .upload_execution import append_upload_log
    from .nomenclature import build_nomenclature_apply_plan, destino_arr

    job_id, conn = t.job_id, t.conn
    append_upload_log(job_id, "info", i18n.t("Aplicando nomenclatura…"), stream="system", conn=conn)
    if t.is_season:
        from .season_pack import build_season_pack_plan
        try:
            plan_pack = build_season_pack_plan(
                t.item_id, conn=conn, cancelable=False,
                **_ajustes_de_pack(t.season_overrides, trackers.id_of(t.job)))
        except Exception as exc:
            _fail(job_id, i18n.t("Error aplicando la nomenclatura del pack de temporada: {error}",
                                 error=texto_de_error(exc)))
            return False
        if plan_pack.get("status") != "valid":
            reason = "; ".join(plan_pack.get("errors") or []) or i18n.t("estado desconocido")
            _fail(job_id, i18n.t("No se pudo aplicar la nomenclatura del pack de temporada: {reason}", reason=reason))
            return False
        if _sin_tipo_en_su_tracker(t, plan_pack.get("source")):
            return False
        t.plan_pack = plan_pack
        _write_snapshot(job_id, "nomenclature_snapshot_json", {
            "media_type": "season",
            "proposed_title": plan_pack.get("season_pack_title"),
            "proposed_torrent_name": plan_pack.get("season_pack_title"),
            "proposed_filename": plan_pack.get("season_pack_title"),
            "series_title": plan_pack.get("series_title"),
            "year": plan_pack.get("year"),
            "season_number": plan_pack.get("season_number"),
            "tmdb_id": plan_pack.get("tmdb_id"),
            "resolution": plan_pack.get("resolution"),
            "source": plan_pack.get("source"),
            "provider_final": plan_pack.get("provider"),
            "video_codec": plan_pack.get("video_codec"),
            "audio_summary": plan_pack.get("audio_summary"),
            "subtitle_summary": plan_pack.get("subtitle_summary"),
            "release_tag": plan_pack.get("release_tag"),
            "episode_names": [ep.get("nombre") for ep in plan_pack.get("episodes", [])],
        }, conn=conn)
        episodes = plan_pack.get("episodes", [])
        t.titulos = {ep["episode_id"]: os.path.splitext(ep.get("nombre") or "")[0] for ep in episodes}
        nombres = _uploads_folder_names(
            t, [(ep["episode_id"], ep.get("source_path"), ep.get("nombre")) for ep in episodes])
        for ep, (_i, _f, nombre) in zip(episodes, nombres):
            origen = ep.get("source_path")
            raw = ep.get("raw_source_path")
            origen = _renombrar_si_esta_en_subidas(
                job_id, ep["episode_id"], origen, nombre, conn, t.renombrados,
                raw_destino=destino_arr(raw, nombre) if raw else None)
            if origen is None:
                return False
            t.ficheros.append((ep["episode_id"], origen, nombre))
        return True

    # Read again: the preconditions step may have pinned a rebuilt proposal (one redone once MediaInfo answered)
    # after this job was loaded, and the one in t.job would apply the old name or refuse a name that is fine now.
    fila = conn.execute("SELECT nomenclature_proposal_id FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
    if fila is not None:
        t.job["nomenclature_proposal_id"] = fila[0]
    try:
        # Read again: the checks may have pinned the proposal that replaced the one the job was queued with.
        pinned = conn.execute("SELECT nomenclature_proposal_id FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
        plan_nombre = build_nomenclature_apply_plan(t.item_id, proposal_id=pinned[0] if pinned else None, conn=conn)
    except Exception as exc:
        _fail(job_id, i18n.t("Error aplicando la nomenclatura: {error}", error=texto_de_error(exc)))
        return False
    if plan_nombre.get("status") != "ready":
        reason = "; ".join(plan_nombre.get("errors") or []) or i18n.t("estado desconocido")
        _fail(job_id, i18n.t("No se pudo aplicar la nomenclatura: {reason}", reason=reason))
        return False
    applied = (copied_name(conn, _copy_source(conn, t.job.get("copia_de_job_id")), t.item, trackers.id_of(t.job))
               or plan_nombre.get("proposal"))
    from .nomenclature import sin_mediainfo
    if sin_mediainfo(applied):
        # Its audio and subtitles would come from Radarr/Sonarr's single codec string, which can name the wrong track.
        _fail(job_id, i18n.t("No se pudo leer el MediaInfo del archivo y el nombre sacaría el audio y los subtítulos "
                             "de Radarr/Sonarr: reintenta la subida cuando el archivo responda, o edita el nombre "
                             "a mano."))
        return False
    from .upload_preflight import formato_de_subida
    if _sin_tipo_en_su_tracker(t, formato_de_subida(t.item, applied)):
        return False
    t.plan_nombre = {**plan_nombre, "proposal": applied}
    if applied:
        _write_snapshot(job_id, "nomenclature_snapshot_json", applied, conn=conn)
    _verify_intake(t, source=plan_nombre["source_path"])
    [(_i, _f, nombre)] = _uploads_folder_names(t, [(t.item_id, plan_nombre["source_path"], plan_nombre["nombre"])])
    if t.job["intake_approval"] != "manual":
        # Never rename the approved file in place, even if the configured folders overlap.
        t.ficheros = [(t.item_id, plan_nombre["source_path"], nombre)]
        return True
    raw = t.item.get("path")
    origen = _renombrar_si_esta_en_subidas(
        job_id, t.item_id, plan_nombre["source_path"], nombre, conn, t.renombrados,
        raw_destino=destino_arr(raw, nombre) if plan_nombre.get("raw_destination_path") and raw else None,
        proposal_id=(plan_nombre.get("proposal") or {}).get("id"))
    if origen is None:
        return False
    t.ficheros = [(t.item_id, origen, nombre)]
    return True


def _edited_languages(job: dict) -> tuple:
    """The track corrections a job was queued with: the ones that change what is written in the file."""
    def load(column: str) -> dict:
        try:
            return json.loads(job.get(column) or "{}") or {}
        except ValueError:
            return {}
    return load("remux_overrides_json"), load("season_overrides_json").get("idiomas") or {}


def _same_corrections(one: dict, other: dict) -> bool:
    """Whether two jobs' track overrides ask for the same. By the track each one is pinned to (fijar_pistas), with its
    UID rounded as the browser sends it: preparing one job may reorder the file, and the other's ids are from before.
    Also by id where the UID is repeated or one of the pins doesn't say (older jobs), and only by id without a pin."""
    pins = [(ov or {}).get("pista") or {} for ov in (*one.values(), *other.values())]
    pinned, known = all(pins), all("repeated_uid" in pin for pin in pins)

    def by_track(overrides: dict) -> dict:
        def key(tid, pin: dict) -> tuple:
            by_id = not known or pin["repeated_uid"]
            return pin["type"], pin["codec"], float(pin["uid"] or 0), str(tid) if by_id else None
        return {key(tid, ov["pista"]) if pinned else str(tid): _without_pin(ov) for tid, ov in overrides.items()}

    return by_track(one) == by_track(other)


def _without_pin(override: dict | None) -> dict:
    return {k: v for k, v in (override or {}).items() if k != "pista"}


def _names_in_use(t: _Trabajo, files: list[tuple[int, str, str]]
                  ) -> tuple[str, dict | None, list[tuple[int, str, str]]] | None:
    """(path, the upload to another tracker that seeds it or None, `files` with the names they have there) of the upload
    this one retries, or of another one of the same item, that already prepared what this one asks for: every torrent
    of it seeds from one content and one name. None when there is none, or its title or corrections are others."""
    from .upload_folder import UPLOADS_ROOT, disk_marked, folder_of, same_content
    mine, my_languages = _edited_languages(t.job)

    def alike(row: dict) -> tuple[bool, bool]:
        theirs, their_languages = _edited_languages(row)
        return _same_corrections(mine, theirs), my_languages == their_languages

    def lacks_mine(row: dict) -> bool:
        return any(asked and not same for asked, same in zip((mine, my_languages), alike(row)))

    def usable_folder(path: str) -> tuple[str, str] | None:
        """Only in an uploads folder whose disk is there: this job may have to redo it in that same place."""
        where = folder_of(os.path.normpath(path))
        return where if where and (where[0] == UPLOADS_ROOT or disk_marked(where[0])) else None

    rows = rows_to_dicts(t.conn.execute(
        "SELECT * FROM upload_jobs WHERE library_item_id = ? AND id != ? AND prepared_path IS NOT NULL "
        "AND adoptada_qbit_hash IS NULL AND (id = ? OR status NOT IN ('cancelled', 'failed') OR torrent_subido = 1) "
        "ORDER BY id = ? DESC, id DESC LIMIT 20",
        (t.item_id, t.job_id, t.job.get("retry_of_job_id"), t.job.get("retry_of_job_id"))).fetchall())
    if any(r["id"] == t.job.get("retry_of_job_id") and not r["torrent_subido"]
           and _title_changed(t.conn, r["id"], t.job_id, t.titulo_previsto) for r in rows):
        return None
    donors = {r["id"]: _preparada_para_otro_tracker(t.conn, os.path.normpath(r["prepared_path"]), t) for r in rows}
    for row in sorted(rows, key=lambda r: not all(alike(r))):
        path = os.path.normpath(row["prepared_path"])
        where = usable_folder(path)
        if where is None or lacks_mine(row):
            continue
        named = _con_nombres_de_la_fuente(path, files, t.is_season)
        if _motivo_preparacion_cambiada(row, path, named, t.is_season) is None:
            donor = donors[row["id"]]
            if donor is None:  # this tracker's own attempt: perhaps a link to what another one seeds
                donor = next((d for d in donors.values() if d and usable_folder(d["prepared_path"]) and not lacks_mine(d)
                              and same_content(d["prepared_path"], path)), None)
                where = usable_folder(donor["prepared_path"]) if donor else where
            return os.path.join(where[1], os.path.basename(path)), donor, named
    return None


def _torrent_title(conn, job_id: int) -> tuple[str | None, list | None]:
    """The title a job goes with, and its episodes' in a pack (None in the jobs from before they were noted)."""
    row = conn.execute("SELECT nomenclature_snapshot_json FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
    try:
        snapshot = json.loads((row and row[0]) or "{}") or {}
    except ValueError:
        snapshot = {}
    return snapshot.get("proposed_torrent_name"), snapshot.get("episode_names")


def _title_changed(conn, before: int, now: int, planned: tuple[str | None, list | None] | None = None) -> bool:
    """Whether job `now` carries another title than job `before`: only what both noted counts. `planned`: the title of
    a job that isn't queued yet, as _torrent_title gives it."""
    return any(a and b and a != b for a, b in zip(_torrent_title(conn, before), planned or _torrent_title(conn, now)))


def _already_sent_with_another_title(t: _Trabajo, name: str) -> bool:
    """Whether the file `name` of the uploads folder already went to this same tracker with another title: a corrected
    re-upload is a torrent of its own, and can't share that file."""
    from .upload_folder import in_uploads_folder
    rows = t.conn.execute(
        "SELECT id, prepared_path FROM upload_jobs WHERE id != ? AND library_item_id = ? AND COALESCE(tracker, ?) = ? "
        "AND prepared_path IS NOT NULL AND (status NOT IN ('cancelled', 'failed') OR torrent_subido = 1)",
        (t.job_id, t.item_id, trackers.POR_DEFECTO, trackers.id_of(t.job))).fetchall()
    return any(os.path.basename(os.path.normpath(r["prepared_path"])) == name and in_uploads_folder(r["prepared_path"])
               and _title_changed(t.conn, r["id"], t.job_id, t.titulo_previsto) for r in rows)


def _own_folder(t: _Trabajo, root: str, sources: list[str]) -> str:
    """Where in the uploads folder `root` this job's files go: its tracker's folder. Or `root` itself for a library item
    that lives right in it: it goes up from where it is. Nor in a folder that is a symlink to elsewhere, where nothing
    could be deleted later."""
    from .upload_folder import is_within, tracker_folder
    if any(os.path.realpath(os.path.dirname(os.path.abspath(s))) == os.path.realpath(root) for s in sources if s):
        return root
    folder = tracker_folder(root, t.job.get("tracker"))
    return folder if is_within(os.path.realpath(folder), os.path.realpath(root)) else root


def _folder_for(t: _Trabajo, name: str, files: list[tuple[int, str, str]]) -> str:
    """The folder where `name` (a file, or a pack's folder) is prepared: this tracker's, in the uploads folder that
    already has it there, so a probe that fails today doesn't move a retry; else in the one the first file links to.
    An extra uploads folder without its disk marker is skipped: maybe its disk isn't mounted."""
    from .upload_folder import UPLOADS_ROOT, disk_marked, root_for, uploads_roots
    sources = [f for _i, f, _n in files if f]
    folders = [_own_folder(t, r, sources) for r in uploads_roots() if r == UPLOADS_ROOT or disk_marked(r)]
    return next((f for f in folders if os.path.lexists(upload_target(f, name))), None) \
        or _own_folder(t, root_for(next(iter(sources), None)), sources)


def _used_elsewhere(t: _Trabajo, folder: str, name: str) -> int | None:
    """The upload to this same tracker that has `name` in another place than `folder`: right in an uploads folder, from
    before each tracker had its own, on another disk, or shared in another tracker's folder (_enlazar_en_su_carpeta). It
    is as taken as if it were in `folder`. Another tracker's upload isn't."""
    from .upload_folder import folder_of
    here = os.path.join(folder, name)
    for row in t.conn.execute(
            "SELECT id, tracker, prepared_path FROM upload_jobs WHERE prepared_path IS NOT NULL AND id != ? "
            "AND (status NOT IN ('cancelled', 'failed') OR torrent_subido = 1)", (t.job_id,)).fetchall():
        path = os.path.normpath(row["prepared_path"])
        if (os.path.basename(path) == name and trackers.id_of(dict(row)) == trackers.id_of(t.job)
                and folder_of(path) is not None and not _same_entry(path, here)):
            return row["id"]
    return None


def _used_by_this_tracker(t: _Trabajo, path: str) -> int | None:
    """The upload that uses `path`, in this tracker's folder, or that already has its name elsewhere."""
    used = _subida_que_lo_usa(t.conn, path, t.job_id)
    return used if used is not None else _used_elsewhere(t, os.path.dirname(path), os.path.basename(path))


def _same_entry(a: str, b: str) -> bool:
    from .upload_folder import same_place
    return same_place(a) == same_place(b)


def _name_is_taken(t: _Trabajo, name: str, sources: list[str]) -> bool:
    """Whether `name` is already in this tracker's folder and can't be redone: another upload seeds or prepares it, or
    nobody accounts for it (a cross-seed made by hand, a deleted upload). What a failed attempt left isn't taken, nor
    is the source itself."""
    from .upload_folder import uploads_roots
    for root in uploads_roots():
        folder = _own_folder(t, root, sources)
        path = os.path.join(folder, name)
        if _used_elsewhere(t, folder, name) is not None:
            return True
        if any(os.path.abspath(s) == os.path.abspath(path) for s in sources):
            continue
        if _subida_que_lo_usa(t.conn, path, t.job_id) is not None or _destino_sin_dueno(t.conn, path, t.job_id, sources) \
                or _uncertain_upload_at(t.conn, path, t.job_id, not_of=(t.item_id, trackers.id_of(t.job))) is not None:
            return True
    return False


def _uploads_folder_names(t: _Trabajo, files: list[tuple[int, str, str]]) -> list[tuple[int, str, str]]:
    """`files` (id, path, eMuwarez name) with the name each one takes in the uploads folder, and the pack's folder in
    `t.carpeta`: the one already seeding, else the release's own or one made in English (shared_file_name.py)."""
    from .upload_execution import append_upload_log
    named, notice = _choose_names(t, files)
    if notice:
        append_upload_log(t.job_id, "info", notice, stream="system", conn=t.conn)
    return named


def _choose_names(t: _Trabajo, files: list[tuple[int, str, str]]) -> tuple[list[tuple[int, str, str]], str | None]:
    """_uploads_folder_names without the log: the names and what to say about them, also for the checks before queueing
    (planned_preparation)."""
    from . import shared_file_name
    if t.job.get("copia_de_job_id"):  # its source's names, set by _paso_preparar
        return files, None
    if in_use := _names_in_use(t, files):
        path, donor, named = in_use
        name = os.path.basename(path)
        if _already_sent_with_another_title(t, name):
            return files, None
        t.carpeta = name
        if donor is not None:
            t.compartida = path
        else:
            t.raiz = os.path.dirname(path)
        return named, i18n.t("Se conserva el nombre que ya tiene en la carpeta de subidas: «{name}».", name=name)

    def with_extension(name: str, path: str) -> str:
        return name if disc_folder_root(path) else name + os.path.splitext(path)[1]

    if t.is_season:
        plan = t.plan_pack or {}
        fields = {ep["episode_id"]: ep.get("fields") or {} for ep in plan.get("episodes", [])}
        marks = ",".join("?" * len(files))
        items = {r["id"]: r for r in rows_to_dicts(t.conn.execute(
            f"SELECT * FROM library_items WHERE id IN ({marks})", [i for i, _f, _n in files]).fetchall())}
        folder, names, origin = shared_file_name.pack_names(
            t.conn, t.item, plan, [(items[i], fields.get(i, {})) for i, _f, _n in files])
        named = [(i, f, with_extension(names[i], f)) for i, f, _n in files]
    else:
        item_id, path, _name = files[0]
        stem, origin = shared_file_name.file_name(t.conn, t.item, (t.plan_nombre or {}).get("proposal") or {})
        folder = with_extension(stem, path)
        named = [(item_id, path, folder)]
    t.conn.commit()  # the English title may have just been cached: what follows writes on other connections
    if not all(shared_file_name.fits(n) for n in (folder, *(n for _i, _f, n in named))) \
            or len({n for _i, _f, n in named}) != len(named) \
            or _name_is_taken(t, folder, [f for _i, f, _n in files]):
        return files, None
    if t.is_season:
        t.carpeta = folder
    return named, (i18n.t("Nombre en la carpeta de subidas: «{name}», el de la release.", name=folder)
                   if origin == shared_file_name.RELEASE else i18n.t(
        "Nombre en la carpeta de subidas: «{name}», generado en inglés: el encode es tuyo o el nombre de la release "
        "no se sabe o no vale para este contenido.", name=folder))


def planned_preparation(conn, item_id: int, tracker: str, files: list[tuple[int, str, str]], *,
                        proposal: dict | None = None, pack: dict | None = None,
                        idiomas: dict | None = None) -> tuple[str, list[tuple[int, str, str]]]:
    """(the upload_target, `files` with the names they would have there) an upload of this item to `tracker` would
    prepare, for the checks before queueing. `files` as in _uploads_folder_names; `proposal` of a movie or episode, or
    the plan of a `pack`; `idiomas`, the languages chosen by position."""
    from .season_pack import _sanitize_pack_folder_name
    row = conn.execute("SELECT * FROM library_items WHERE id = ?", (item_id,)).fetchone()
    # Queueing it would chain it to this one, whose file name it may keep.
    job = {"tracker": tracker, "retry_of_job_id": (_find_latest_job_for_item(conn, item_id, tracker) or {}).get("id")}
    if idiomas and pack:
        job["season_overrides_json"] = json.dumps({"idiomas": idiomas})
    elif idiomas:
        job["remux_overrides_json"] = _corrections_with(conn, item_id, files[0][1], idiomas)
    t = _Trabajo(job_id=0, conn=conn, job=job, item=dict(row), item_id=item_id, is_season=pack is not None,
                 overrides=None, season_overrides={}, plan_pack=pack, plan_nombre={"proposal": proposal or {}},
                 titulo_previsto=(pack.get("season_pack_title"), [ep.get("nombre") for ep in pack.get("episodes") or []])
                 if pack is not None else ((proposal or {}).get("proposed_torrent_name"), None))
    named, _notice = _choose_names(t, files)
    name = named[0][2] if pack is None else (
        t.carpeta or _sanitize_pack_folder_name(pack.get("season_pack_title") or ""))
    return t.compartida or upload_target(t.raiz or _folder_for(t, name, named), name), named


def _corrections_with(conn, item_id: int, file: str, idiomas: dict) -> str:
    """The track corrections a job with these languages (by position) would carry: another job's of this item when it
    chose the same ones (the browser also sends names, unknown here), so that the two are seen as alike."""
    from .mkv_remux import IDIOMAS_ELEGIBLES

    def languages(overrides: dict) -> dict:
        return {tid: {"language": ov["language"], "pista": ov.get("pista")} for tid, ov in overrides.items()
                if (ov or {}).get("language") in IDIOMAS_ELEGIBLES}

    # Unlike in a pack, what is chosen for one file wins over what the track's name says.
    chosen = _overrides_de_pack(file, {"idiomas": idiomas}, keep_named=False) or {}
    for row in conn.execute("SELECT remux_overrides_json FROM upload_jobs WHERE library_item_id = ? "
                            "AND remux_overrides_json IS NOT NULL ORDER BY id DESC LIMIT 20", (item_id,)):
        if chosen and _same_corrections(languages(_edited_languages({"remux_overrides_json": row[0]})[0]), chosen):
            return row[0]
    return json.dumps(chosen)


def _paso_preparar(t: _Trabajo) -> bool:
    """Pistas, título interno y enlace en la carpeta de subidas, fichero a
    fichero (_preparar_fichero). Lo que Uploadrr recibe vive siempre ahí; para
    un pack, además, torf nombra el torrent con la carpeta."""
    from .upload_execution import append_upload_log, update_phase_progress
    from .mkv_remux import modo_pistas, toca_el_fichero
    from .upload_folder import (LINKS_LOCK, in_uploads_folder, prepare_disc_folder,
                                plain_link, prepare_pack_folder, prepare_single_file)
    from .uploadrr_contract import get_allowed_roots
    from .nomenclature import marcar_nombre_aplicado

    job_id, conn, ficheros, is_season = t.job_id, t.conn, t.ficheros, t.is_season
    modo_de_pistas = modo_pistas(conn)
    automatic = t.job["intake_approval"] != "manual"
    if not toca_el_fichero(modo_de_pistas):
        append_upload_log(
            job_id, "info",
            i18n.t("Renombrar/Ordenar pistas está en Ninguno: no se tocan las pistas ni el título interno."),
            stream="system", conn=conn,
        )
    fuera = next((f for _i, f, _n in ficheros if f and _fuera_de_raices(f, conn)), None)
    if fuera:
        _fail(job_id, i18n.t("El archivo está fuera de los allowed_roots configurados: {path}", path=fuera))
        return False

    if is_season:
        from .season_pack import _sanitize_pack_folder_name
        carpeta_pack = t.carpeta or _sanitize_pack_folder_name(t.plan_pack.get("season_pack_title") or "")
    nombre_destino = carpeta_pack if is_season else ficheros[0][2]
    # Chosen before the path is recorded. What is already prepared (`t.raiz`) is checked, recorded and, if it comes to
    # that, redone in its own folder, never in another one that has a file of the same name: that one may be seeding.
    if t.compartida and _preparada_para_otro_tracker(conn, t.compartida, t) is None:
        t.compartida = None  # deleted since the names were chosen: prepared from the library, like any other
    raiz = t.raiz or os.path.dirname(t.compartida or "") or _folder_for(t, nombre_destino, ficheros)
    t.destino_uploadrr = t.compartida or upload_target(raiz, nombre_destino)
    copia_de = t.job.get("copia_de_job_id")
    if copia_de:
        # «Subir también a…»: el fichero y el nombre de la subida de origen, aunque la nomenclatura haya cambiado luego.
        from .upload_execution import get_upload_job
        fuente = get_upload_job(copia_de, conn=conn)
        if not fuente or not fuente.get("prepared_path"):
            _fail(job_id, i18n.t("La subida #{job_id} ya no tiene fichero en la carpeta de subidas: no hay qué subir "
                                 "también.", job_id=copia_de))
            return False
        t.destino_uploadrr = t.compartida = fuente["prepared_path"]
        t.ficheros = ficheros = _con_nombres_de_la_fuente(t.destino_uploadrr, ficheros, is_season)
        # The name it goes out with: its group and the rules of a later copy are read from here.
        if fuente.get("nomenclature_snapshot_json") and not _takes_its_own_name(conn, copia_de, trackers.id_of(t.job)):
            conn.execute("UPDATE upload_jobs SET nomenclature_snapshot_json = ? WHERE id = ?",
                         (fuente["nomenclature_snapshot_json"], job_id))
            conn.commit()
    # La ruta se apunta ANTES de crearla: así un borrado de otra subida la ve en uso.
    with LINKS_LOCK:
        otra = _subida_que_lo_usa(conn, t.destino_uploadrr, job_id)
        if otra is None and not t.compartida:
            otra = _used_elsewhere(t, raiz, nombre_destino)
        # The user confirmed the retries of this chain, not another's. The item's own file isn't replaced: it stays.
        in_place = any(f and _same_entry(f, t.destino_uploadrr) for _i, f, _n in ficheros)
        if otra is None and not t.compartida and not in_place:
            otra = _uncertain_upload_at(conn, t.destino_uploadrr, job_id, not_of=(t.item_id, trackers.id_of(t.job)))
        # La misma subida a otro tracker: se comparte su fichero en vez de rehacerlo.
        de_otro_tracker = _preparada_para_otro_tracker(conn, t.destino_uploadrr, t) if otra is not None else None
        # Lo que ya hay en el destino y no explica ninguna subida no se rehace ni se apunta como propio: puede ser lo
        # que siembra una borrada, y borrar después esta subida se lo llevaría.
        sin_dueno = otra is None and _destino_sin_dueno(conn, t.destino_uploadrr, job_id, [f for _i, f, _n in ficheros])
        if (otra is None and not sin_dueno) or de_otro_tracker is not None:
            conn.execute("UPDATE upload_jobs SET prepared_path = ?, updated_at = ? WHERE id = ?",
                         (t.destino_uploadrr, _now_iso(), job_id))
            conn.commit()
        if de_otro_tracker is not None:
            motivo = _motivo_preparacion_cambiada(de_otro_tracker, t.destino_uploadrr, t.ficheros, is_season,
                                                  sin_huellas_vale=bool(copia_de))
            if not motivo:
                otra = _enlazar_en_su_carpeta(t)
    if de_otro_tracker is not None and (motivo or otra is None):
        return _reutilizar_de_otro_tracker(t, de_otro_tracker, motivo)
    if copia_de and otra is None:
        _fail(job_id, i18n.t("«{file}» ya no lo siembra la subida #{job_id}: «Subir también a…» solo reutiliza un "
                             "fichero que sigue en la carpeta de subidas.",
                             file=os.path.basename(t.destino_uploadrr), job_id=copia_de))
        return False
    if otra is not None:
        _fail(job_id, i18n.t("«{file}» es de la subida #{job_id}, que lo siembra o lo tiene en qBittorrent: no se "
                             "rehace para no romper ese torrent. Abre la subida #{job_id} para ver su estado: si ya "
                             "está en su tracker, no hace falta volver a subirlo.",
                             file=os.path.basename(t.destino_uploadrr), job_id=otra))
        return False

    disc_root = None if is_season else disc_folder_root(ficheros[0][1])
    if disc_root and in_uploads_folder(disc_root):
        # Unlike a single file, a disc is not used in place: preparing it would link it next to itself, or (with
        # the release's name) collide with it. Its files are never touched.
        _fail(job_id, i18n.t("El disco ya está en la carpeta de subidas ({path}): la app prepara un disco desde la "
                             "biblioteca. Déjalo fuera de {folder} y vuelve a intentarlo.",
                             path=disc_root, folder=raiz))
        return False

    # Un reintento que reanuda reutiliza los ficheros que dejó preparados la subida anterior (lo caro:
    # pistas, título interno y enlaces) si siguen valiendo; si no, lo rehace como siempre.
    if t.job.get("reutiliza_preparacion"):
        anterior, motivo_no = _motivo_no_reutilizable(t.job, t.destino_uploadrr, ficheros, is_season, conn)
        if anterior is None:
            append_upload_log(job_id, "info", i18n.t("No se reutiliza la preparación anterior: {reason}. Se prepara de "
                                                     "nuevo.", reason=motivo_no), stream="system", conn=conn)
        else:
            # Con los ficheros de la anterior, Uploadrr también reanuda (`--resume`): reutiliza las capturas y el
            # torrent que dejó hechos, pero solo si fue la anterior quien lo lanzó (upload_steps.uploadrr_can_resume).
            # Con ficheros rehechos o un tmp de otra preparación, empieza de cero.
            # Sin `process_id` la anterior no llegó a lanzarlo (falló preparando su config, p. ej.).
            reanuda = anterior.get("process_id") is not None and uploadrr_can_resume(
                anterior.get("status"), anterior.get("etapa_parada"), anterior.get("pasos_uploadrr_json"))
            # Si reanuda, hereda los pasos que dejó hechos: un fallo antes del primer `Step done` no debe borrarlos.
            pasos = anterior.get("pasos_uploadrr_json") if reanuda else None
            conn.execute("UPDATE upload_jobs SET remux_snapshot_json = ?, huellas_preparacion_json = ?, "
                         "reanuda_uploadrr = ?, pasos_uploadrr_json = ? WHERE id = ?",
                         (anterior["remux_snapshot_json"], anterior["huellas_preparacion_json"], int(reanuda), pasos,
                          job_id))
            conn.commit()
            update_phase_progress(job_id, "remux", 100)
            aprovecha = substeps_it_would_reuse(anterior.get("status"), anterior.get("etapa_parada"),
                                                anterior.get("pasos_uploadrr_json"))
            append_upload_log(
                job_id, "info",
                i18n.t("Se reutiliza la preparación de la subida #{job_id}: «{file}» ya está lista en la carpeta de "
                       "subidas.", job_id=anterior["id"], file=os.path.basename(t.destino_uploadrr))
                + (i18n.t(" Uploadrr no repetirá: {steps}.", steps=", ".join(n.lower() for n in aprovecha))
                   if aprovecha else ""),
                stream="system", conn=conn,
            )
            if sin_dueno:  # reutilizarlo sin rehacerlo sí vale: ahora es de esta subida
                with LINKS_LOCK:
                    conn.execute("UPDATE upload_jobs SET prepared_path = ?, updated_at = ? WHERE id = ?",
                                 (t.destino_uploadrr, _now_iso(), job_id))
                    conn.commit()
            t.preparada = {"status": "ready", "metodos": [i18n.t("reutilizada")]}
            t.que = _lo_preparado(ficheros, is_season)
            return True

    if sin_dueno:
        _fail(job_id, i18n.t("«{file}» ya existe en la carpeta de subidas y puede estar sembrándose (de una subida "
                             "que se borró de la lista, por ejemplo): no se rehace para no romper ese torrent. Si "
                             "qBittorrent ya no lo siembra, bórralo a mano de {folder} y vuelve a intentarlo; si lo "
                             "siembra, no se puede preparar otra subida de este contenido mientras siga ahí.",
                             file=os.path.basename(t.destino_uploadrr), folder=os.path.dirname(t.destino_uploadrr)))
        return False

    if toca_el_fichero(modo_de_pistas) and not automatic and not disc_root:
        with LINKS_LOCK:
            _clear_other_folders(conn, t.destino_uploadrr, [f for _i, f, _n in ficheros])

    por_nombre = {n: i for i, _f, n in ficheros}
    # The proposal the file was named with: another one saved since doesn't name its internal title either.
    applied = (t.plan_nombre or {}).get("proposal") or {}
    nombre_aplicado = applied.get("proposed_torrent_name") or applied.get("proposed_filename")
    resultados = t.resultados
    total = len(ficheros)
    cancelada = False

    def escrito() -> None:
        t.original_escrito = True

    def preparar(origen: str, destino: str) -> str:
        nonlocal cancelada
        idx = len(resultados)
        fid = por_nombre[os.path.basename(destino)]

        def progreso(pct: int) -> None:
            update_phase_progress(job_id, "remux", int((idx * 100 + pct) / total))

        # En un pack, solo los idiomas elegidos para las pistas sin idioma, por capítulo.
        _verify_intake(t, source=origen)
        try:
            r = _preparar_fichero(job_id, fid, origen, destino, modo_de_pistas, conn,
                                  overrides=_overrides_de_pack(origen, t.season_overrides) if is_season
                                  else t.overrides, on_progress=progreso, de_pack=is_season, on_edit=escrito,
                                  nombre_del_titulo=t.titulos.get(fid) if is_season else nombre_aplicado,
                                  approved=json.loads(t.job["intake_approval"])["file"] if automatic else None)
        except PreparationCancelled:
            cancelada = True
            raise
        resultados.append({**r, "item_id": fid})
        update_phase_progress(job_id, "remux", int((idx + 1) * 100 / total))
        return r["metodo"]

    if is_season:
        preparada = prepare_pack_folder(carpeta_pack, [(f, n) for _i, f, n in ficheros], root=raiz,
                                        prepare=preparar)
        t.que = i18n.t("{n} capítulo(s)", n=preparada.get("cuantos", 0))
    elif disc_root:
        # A BDMV folder: its tree, linked as it is (nothing inside a disc is edited), under the release's name.
        preparada = prepare_disc_folder(ficheros[0][2], disc_root, root=raiz,
                                        link=functools.partial(plain_link, roots=get_allowed_roots(conn)))
        t.que = i18n.t("el disco")
    else:
        preparada = prepare_single_file(ficheros[0][1], ficheros[0][2], root=raiz, prepare=preparar)
        t.que = i18n.t("el archivo")
    if cancelada:
        append_upload_log(job_id, "info", i18n.t("Subida cancelada; se detiene la preparación."), stream="system",
                          conn=conn)
        return False
    if preparada["status"] != "ready":
        _fail(job_id, i18n.t("No se pudo preparar la subida en la carpeta de subidas: {errors}",
                             errors="; ".join(preparada["errors"])))
        return False
    t.preparada = preparada
    if disc_root:
        resultados.append({"item_id": t.item_id, "omitida": i18n.t("es un disco completo"), "pistas": None,
                           "original_editado": False, "metodo": ", ".join(preparada["metodos"])})

    for r, (_i, _f, n) in zip(resultados, ficheros):
        ruta = os.path.join(t.destino_uploadrr, n) if is_season else t.destino_uploadrr
        marcar_nombre_aplicado(r["item_id"], ruta, conn=conn,
                               proposal_id=None if is_season else (t.plan_nombre.get("proposal") or {}).get("id"))

    def foto(r: dict) -> dict:
        return {"omitida": r["omitida"]} if r["omitida"] else {"ordered_tracks": r["pistas"] or []}
    if automatic:
        # Reuse and retries inherit this snapshot. A copy must never be approved from its current path alone.
        snapshot = {**foto(resultados[0]), "intake_mode": modo_de_pistas,
                    "intake_source": json.loads(t.job["intake_approval"])["file"],
                    "intake_copy": resultados[0].get("intake_copy")}
        _write_snapshot(job_id, "remux_snapshot_json", snapshot, conn=conn)
    elif not toca_el_fichero(modo_de_pistas):
        _write_snapshot(job_id, "remux_snapshot_json", {"omitida": i18n.t("Ninguno")}, conn=conn)
    elif is_season:
        episodios = {ep["episode_id"]: ep for ep in t.plan_pack.get("episodes", [])}
        _write_snapshot(job_id, "remux_snapshot_json", {"episodes": [
            {"episode_id": r["item_id"], "title": episodios[r["item_id"]].get("title"),
             "episode_number": episodios[r["item_id"]].get("episode_number"), **foto(r)}
            for r in resultados]}, conn=conn)
    else:
        _write_snapshot(job_id, "remux_snapshot_json", foto(resultados[0]), conn=conn)
    # La huella de los originales YA preparados (la preparación puede haber editado alguno): un reintento
    # solo reutiliza lo preparado si siguen igual.
    conn.execute("UPDATE upload_jobs SET huellas_preparacion_json = ? WHERE id = ?",
                 (json.dumps({n: _huella_de(f) for _i, f, n in ficheros}), job_id))
    conn.commit()
    update_phase_progress(job_id, "remux", 100)
    return True


def _tras_preparar(t: _Trabajo) -> None:
    """El resumen de lo preparado y, si hace falta, la relectura en
    Radarr/Sonarr. Va con la fase ya cerrada, y aunque hayan cancelado: lo que
    se renombró o se escribió en el original ya está hecho, y Radarr/Sonarr
    tiene que enterarse igual."""
    from .upload_execution import append_upload_log
    editados = sum(1 for r in t.resultados if r["original_editado"])
    append_upload_log(
        t.job_id, "info",
        i18n.t("Preparado para subir: {what} en «{file}» ({methods}).", what=t.que,
               file=os.path.basename(t.destino_uploadrr), methods=", ".join(t.preparada["metodos"]))
        + " " + (i18n.t("Se editaron {n} original(es) que no compartía nadie.", n=editados)
                 if editados else i18n.t("Los originales no se han tocado.")),
        stream="system", conn=t.conn,
    )
    _releer_en_arr(t)


def _releer_en_arr(t: _Trabajo) -> None:
    """Radarr/Sonarr solo tiene algo que releer si se renombró o se escribió en el original. Una vez por subida: al
    preparar, o al acabar si no llegó (falló o se canceló con algún capítulo ya cambiado)."""
    from .upload_execution import append_upload_log
    if not t.arr_avisado and (t.renombrados or t.original_escrito):
        t.arr_avisado = True
        from .library import refresh_arr_and_resync
        refresh_arr_and_resync(
            t.conn, t.item_id,
            on_log=lambda level, message: append_upload_log(t.job_id, level, message, stream="system", conn=t.conn),
        )


def _paso_iniciar(t: _Trabajo) -> bool:
    """Comprobación final (requisitos y vista previa del comando, ya contra el
    fichero definitivo) y arranque de Uploadrr."""
    from .upload_execution import append_upload_log, start_upload_job
    from .upload_execution import CONFIRMATION_TOKEN as START_TOKEN

    append_upload_log(t.job_id, "info", i18n.t("Preparando la subida…"), stream="system", conn=t.conn)
    if not _populate_ready(t.job_id, t.item_id, conn=t.conn, season_overrides=t.season_overrides,
                           applied=(t.plan_nombre or {}).get("proposal")):
        return False  # _populate_ready ya apuntó el motivo
    try:
        _verify_intake(t, prepared=t.destino_uploadrr)
        result = start_upload_job(t.job_id, dry_run=False, start=True, confirmation=START_TOKEN, conn=t.conn,
                                  pre_gated=True)
    except IntakeRejected as exc:
        _fail(t.job_id, _intake_failure_message(exc), desde=("ready",), desde_etapa="preflight")
        return False
    except Exception as exc:
        # Only this step owns the freshly prepared row. A direct start that
        # claimed its waiting stage, or a terminal row, must not be overwritten.
        logger.exception("Falló la comprobación final o el inicio de Uploadrr para la subida %s", t.job_id)
        _fail(t.job_id, i18n.t("Error inesperado: {error}", error=texto_de_error(exc)),
              desde=("ready",), desde_etapa="preflight")
        return False
    if result.get("error"):
        _fail(t.job_id, result.get("message") or "; ".join(result.get("errors") or [])
              or i18n.t("No se pudo iniciar la subida."), desde=("ready",), desde_etapa="preflight")
        return False
    t.puerta_traspasada = True
    return True


@dataclass(frozen=True)
class Paso:
    """Un paso de la preparación de una subida.

    Antes de cada uno, la preparación escribe `stage` en la fila, y ese es su
    punto de cancelación: si el usuario canceló mientras corría el anterior,
    se para ahí (ver job_was_cancelled). `fase` es la fila de Fases que pasa a
    «en curso»; `cierra_fase`, si la cierra el propio paso al terminar.
    `despues` corre con la fase ya cerrada y no tiene punto de cancelación."""
    clave: str
    stage: str
    correr: Callable[[_Trabajo], bool]  # False: el paso ya ha apuntado el fallo
    fase: str | None = None
    cierra_fase: bool = True
    despues: Callable[[_Trabajo], None] | None = None


PASOS: tuple[Paso, ...] = (
    # Sin fila de Fases propia: «Inicio de Uploadrr» solo empieza cuando de
    # verdad es el paso en curso (abajo). Un trabajo solo tiene una fase en
    # curso a la vez (build_phase_state), así que empezarla aquí la dejaba en
    # «Pendiente» en cuanto empezaba la nomenclatura, con un started_at y una
    # Duración de este rato (pasó el 2026-07-28). Y `stage` es `nomenclature`
    # y no `verificacion_presubida` por lo mismo en la otra vía de pintado
    # (compute_progress_phase en upload_execution.py, la que leen las
    # etiquetas de "actividad actual" mientras progress_json no tiene fase en
    # curso): con la otra, un trabajo recién salido de la cola enseñaba
    # «Iniciando Uploadrr» antes que la nomenclatura.
    Paso("comprobar", stage="nomenclature", correr=_paso_comprobar),
    Paso("nombre", stage="nomenclature", fase="nomenclature", correr=_paso_nombre),
    Paso("preparar", stage="remux", fase="remux", correr=_paso_preparar, despues=_tras_preparar),
    # «Inicio de Uploadrr» no se cierra aquí: abarca también el procesado de
    # metadatos del propio Uploadrr (uploadrr_progress.PHASE_KEY_ALIASES),
    # y advance_running_phase() la cierra cuando llega su siguiente salida real
    # (screenshots_generate), como cualquier otra fase agrupada.
    Paso("iniciar", stage="verificacion_presubida", fase="verificacion_presubida",
         correr=_paso_iniciar, cierra_fase=False),
)


def _run_queued_job(job_id: int) -> None:
    from .upload_execution import (
        append_upload_log, mark_phase_started, mark_phase_done, _upload_concurrency_gate, _esta_cancelado,
    )

    # Full serialization of "Subidas en paralelo": a queued job takes its
    # concurrency slot HERE, before any preprocessing (verificación
    # pre-subida/nomenclatura/remux) — not just around the heavy Uploadrr
    # subprocess like before. Ownership transfers to that subprocess's own
    # thread once it's actually spawned (_paso_iniciar sets
    # puerta_traspasada right after start_upload_job succeeds, and
    # pre_gated=True tells that thread not to double-acquire); every failure
    # path before that point falls through to the `finally` below and
    # releases it immediately, so a job that never gets that far can't
    # deadlock the queue.
    # Antes que la plaza: la del mismo contenido a otro tracker va primero, y esperarla no ocupa plaza.
    try:
        # Checked again after the wait: the library can replace the original while an earlier job runs.
        if _copy_no_longer_valid(job_id) or not _esperar_a_la_anterior(job_id) or _copy_no_longer_valid(job_id):
            return
        # A CLI cancellation is visible through SQLite, even from another process.
        if not _upload_concurrency_gate.acquire(job_id, cancelada=lambda: _esta_cancelado(job_id)):
            return
    except Exception as exc:
        # Acquisition did not succeed: fail this queued job if it still belongs to us, but release no slot.
        logger.exception("No se pudo iniciar la preparación de la subida %s", job_id)
        _fail(job_id, i18n.t("Error inesperado: {error}", error=texto_de_error(exc)), desde=("queued", "preparing"))
        return

    conn = None
    trabajo = None
    paso_actual = None
    lanzada = False
    try:
        empezada = time.monotonic()
        log_event(logger, "upload_prep", "start", "Preparación de la subida", job=job_id)
        conn = connect()
        # And once more with the slot: waiting for it can take as long as the uploads ahead of it.
        if _copy_no_longer_valid(job_id):
            return
        trabajo = _cargar_trabajo(job_id, conn)
        if trabajo is None:
            return
        for i, paso in enumerate(PASOS):
            _verify_intake(trabajo, source=trabajo.ficheros[0][1] if trabajo.ficheros else None,
                           prepared=trabajo.destino_uploadrr or None)
            if not _mark(job_id, stage=paso.stage, **({"started_at": _now_iso()} if i == 0 else {})):
                append_upload_log(job_id, "info", i18n.t("Subida cancelada; se detiene la preparación."),
                                  stream="system", conn=conn)
                return
            paso_actual = paso.clave
            if paso.fase:
                mark_phase_started(job_id, paso.fase)
            if not paso.correr(trabajo):
                return  # the step already failed the job (`_fail`) or saw it cancelled
            if paso.fase and paso.cierra_fase:
                mark_phase_done(job_id, paso.fase)
            if paso.despues:
                paso.despues(trabajo)
        lanzada = True
    except IntakeRejected as exc:
        _fail(job_id, _intake_failure_message(exc))
    except Exception as exc:
        # Last-resort net: every step above already has its own try/except
        # that fails the job with a specific reason, but anything genuinely
        # unanticipated here (a bug in the orchestration itself, a DB hiccup
        # under concurrent jobs, a KeyError from unexpected data shape...)
        # must still end with the job marked failed and the real traceback
        # in Activity — not a job silently stuck forever with nothing but a
        # stderr traceback nobody but the server console ever sees. Same
        # safety net _run_uploadrr_subprocess() already has; this was the
        # one orchestrator missing it.
        logger.exception("Job %s: excepción inesperada en _run_queued_job", job_id)
        if not (trabajo and trabajo.puerta_traspasada):
            _fail(job_id, i18n.t("Error inesperado: {error}", error=texto_de_error(exc)), desde=("queued", "preparing"))
    finally:
        if not (trabajo and trabajo.puerta_traspasada):
            _upload_concurrency_gate.release()  # before the log line, so a slow log never holds the slot
        if conn is not None:
            if trabajo:
                try:
                    _releer_en_arr(trabajo)
                except Exception:
                    logger.exception("Job %s: no se pudo avisar a Radarr/Sonarr de lo ya cambiado", job_id)
            _log_fin_de_preparacion(conn, job_id, lanzada, paso_actual, empezada)
            conn.close()


def _log_fin_de_preparacion(conn, job_id: int, lanzada: bool, paso: str | None, empezada: float) -> None:
    """The preparation's end line (or fail, with the job's error), with how long it took. Never raises."""
    try:
        if lanzada:
            log_event(logger, "upload_prep", "end", "Preparación de la subida", job=job_id, resultado="lanzada",
                      durationMs=duration_ms(empezada))
            return
        fila = conn.execute("SELECT status, error_message FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
        estado = fila["status"] if fila else None
        if estado == "failed":
            log_event(logger, "upload_prep", "fail", "La preparación de la subida falló", job=job_id, paso=paso,
                      durationMs=duration_ms(empezada), error=fila["error_message"])
        else:
            log_event(logger, "upload_prep", "end", "Preparación de la subida", job=job_id, paso=paso,
                      resultado=estado or "?", durationMs=duration_ms(empezada))
    except Exception:
        logger.debug("Job %s: no se pudo escribir el fin de la preparación en el log", job_id, exc_info=True)


def dashboard_upload_counters(conn) -> dict:
    """Los contadores de subidas del Panel. Vivían dentro del endpoint."""
    from .upload_execution.consultas import CONDICION_PUNTA
    try:
        cuentas = {r["status"]: int(r["cnt"] or 0) for r in conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM upload_jobs GROUP BY status")}
        # Como Subidas: una fallida ya reintentada no cuenta.
        fallidas = conn.execute(f"SELECT COUNT(*) FROM upload_jobs WHERE status = 'failed' AND {CONDICION_PUNTA}").fetchone()[0]
        ultima = conn.execute("SELECT MAX(updated_at) AS last_at FROM upload_jobs").fetchone()
        return {
            "uploads_ready": cuentas.get("ready", 0),
            "uploads_running": cuentas.get("running", 0),
            "uploads_completed": cuentas.get("completed", 0),
            "uploads_failed": int(fallidas or 0),
            "last_upload_at": ultima["last_at"] if ultima else None,
        }
    except Exception:
        return {"uploads_ready": 0, "uploads_running": 0, "uploads_completed": 0,
                "uploads_failed": 0, "last_upload_at": None}

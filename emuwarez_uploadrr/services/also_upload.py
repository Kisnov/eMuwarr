"""«Subir también a…»: lo que ya está en un tracker (una subida completada hecha con eMuwarr) se sube a otro con su clave
(de eMuwarez a N.O.B.S o Milnueve, o al revés) con el mismo fichero de la carpeta de subidas, el mismo nombre y las
mismas piezas, para sembrar los dos torrents desde el mismo fichero sin volver a preparar ni a hashear nada.

Cada destino es un trabajo normal de la cola (upload_queue.queue_copia_a_otro_tracker) que apunta en
`copia_de_job_id` la subida de origen: reutiliza su preparación y, si su `tmp/<nombre>` ya no tiene un BASE.torrent que
valga, Uploadrr lo hace con el torrent de otro tracker (`--base-desde <TK>:<id>`,
upload_execution.consultas.base_desde_para). Varias a la vez van como un lote (services/batches.py) y respetan «Subidas en
paralelo» como cualquier subida: solo las que elige el usuario, nada en bloque por su cuenta.

Un tracker cuyo catálogo local ya tiene lo mismo igual o mejor (subido a mano o con otra herramienta) no se ofrece,
como en el Resumen del asistente; sin catálogo leído, se ofrece con un aviso. Tampoco el que no lo admite por sus
normas (idiomas, tipo). Si ya tiene algo y no está claro que la copia lo mejore, se ofrece con la nota «revisar»: la
ventana no lo marca sola.

Antes de encolar se mira en qBittorrent que el torrent de origen está entero con ese fichero como contenido: si no,
el nuevo torrent no tendría de dónde sembrarse."""
from __future__ import annotations

import json
import os
import sqlite3

from .. import i18n
from ..database import rows_to_dicts
from . import emu_catalog, seeding_qbit, trackers
from .batches import MAX_BATCH_ITEMS, new_batch_id
from .mkv_remux import idiomas_elegidos, idiomas_por_posicion
from .tracker_rules import rules_for_upload, season_entries
from .upload_execution.consultas import tracker_del_trabajo


class AlsoUploadRejected(Exception):
    """Nada encolado: falta algo que haría fallar a todos (un tracker sin clave, una petición vacía)."""


def targets(conn: sqlite3.Connection) -> list[trackers.Tracker]:
    """Los trackers a los que se puede subir también: los que tienen su clave puesta, eMuwarez también."""
    return [t for t in trackers.para_subir(conn) if trackers.tiene_clave(conn, t)]


def _tracker_reason(conn: sqlite3.Connection, tracker_id: str) -> str | None:
    """trackers.motivo_para_no_subir, y además sin la clave de eMuwarez: aquí no hay asistente que la pida."""
    reason = trackers.motivo_para_no_subir(conn, tracker_id)
    if reason or trackers.tiene_clave(conn, trackers.obtener(tracker_id)):
        return reason
    return i18n.t("Falta la clave de API de {nombre}: ponla en Configuración.",
                  nombre=trackers.obtener(tracker_id).nombre)


def _source_reason(job: dict | None) -> str | None:
    """None si `job` es una subida completada que se puede subir también a otro tracker; si no, por qué no."""
    if not job:
        return i18n.t("Subida no encontrada.")
    if job.get("status") != "completed":
        return i18n.t("La subida #{id} no está completada.", id=job["id"])
    if not str(job.get("result_torrent_id") or "").strip().isdecimal():
        return i18n.t("La subida #{id} no tiene apuntado el id de su torrent en {tracker}.", id=job["id"],
                      tracker=tracker_del_trabajo(job).nombre)
    if not job.get("library_item_id"):
        return i18n.t("La subida #{id} ya no tiene su elemento en la biblioteca.", id=job["id"])
    if not job.get("prepared_path") or not os.path.exists(job["prepared_path"]):
        return i18n.t("El fichero de la subida #{id} ya no está en la carpeta de subidas.", id=job["id"])
    return None


def _library_reason(conn: sqlite3.Connection, job: dict) -> str | None:
    """Why `job` can't be copied because the library replaced its original since it went up; None otherwise. Checked
    before offering or enqueuing, so it doesn't wait for a slot and read every episode just to fail at naming."""
    from .upload_queue import copy_source_changed_reason
    return copy_source_changed_reason(conn, job)


def _uploads_by_tracker(conn: sqlite3.Connection, item_ids: list[int]) -> dict[tuple[int, str], int]:
    """(elemento, tracker) → la última subida de ese elemento a ese tracker, en una sola consulta."""
    if not item_ids:
        return {}
    rows = conn.execute(
        f"SELECT library_item_id, tracker, MAX(id) AS id FROM upload_jobs "
        f"WHERE library_item_id IN ({','.join('?' * len(item_ids))}) GROUP BY library_item_id, tracker",
        item_ids,
    ).fetchall()
    return {(f["library_item_id"], f["tracker"] or trackers.POR_DEFECTO): f["id"] for f in rows}


def _target_reason(conn: sqlite3.Connection, job: dict, tracker_id: str,
                   existing: dict[tuple[int, str], int]) -> str | None:
    """None si se puede crear la subida de `job` a `tracker_id`; si no, por qué no. Su propio tracker no sale nunca:
    `job` misma está en `existentes`."""
    reason = _tracker_reason(conn, tracker_id)
    if reason:
        return reason
    other = existing.get((job["library_item_id"], tracker_id))
    if other:
        # Una fallida se reintenta desde su propia página: así sigue su cadena de reintentos.
        return i18n.t("Ya hay una subida de este contenido a {tracker} (#{id}).",
                      tracker=trackers.obtener(tracker_id).nombre, id=other)
    return None


def _conclusion(conn: sqlite3.Connection, job: dict, tracker_id: str, *,
                local: emu_catalog.ComparisonInput | None = None, name: dict | None = None) -> dict | None:
    """Lo que concluye el catálogo local de `tracker_id` de lo de `job` (emu_catalog.conclusion_duplicados); None si
    no tiene nada o no hay catálogo."""
    # Lo del nombre con que se subió: el fichero de la biblioteca puede haber cambiado después.
    if name is None:
        name = json.loads(job.get("nomenclature_snapshot_json") or "{}")
    comparison = emu_catalog.get_item_comparison(conn, job["library_item_id"], tracker=trackers.obtener(tracker_id),
                                                 resolution=name.get("resolution"), source=name.get("source"),
                                                 codec=name.get("video_codec"), audio=name.get("audio_summary"), local=local)
    return comparison.get("conclusion")


def _catalog_reason(conn: sqlite3.Connection, job: dict, tracker_id: str) -> str | None:
    """Si el catálogo local de `tracker_id` ya tiene lo de `job` igual o mejor, por qué no subirlo; si no, o sin
    catálogo, None."""
    if (_conclusion(conn, job, tracker_id) or {}).get("ya_lo_tiene"):
        return emu_catalog.motivo_ya_lo_tiene(trackers.obtener(tracker_id))
    return None


def _rule_input(conn: sqlite3.Connection, job: dict, item: dict | None, *,
                unread: bool) -> tuple[dict, dict] | None:
    """Read the source's media and overrides once; each destination applies its own rules."""
    if not item:
        return None

    def chosen(column: str) -> dict:
        try:
            return json.loads(job.get(column) or "{}") or {}
        except ValueError:
            return {}

    season = chosen("season_overrides_json")
    overrides, languages = chosen("remux_overrides_json") or None, season.get("idiomas")
    if unread and (idiomas_elegidos(overrides) or idiomas_por_posicion(languages)):
        return None
    item = dict(item)
    if unread and item.get("item_type") != "season" and not item.get("audio_languages"):
        # Without reading the video there is nothing to judge: unverified is not a refusal (the enqueue check reads it).
        return None
    if not unread and item.get("item_type") != "season":
        # The languages of the file the copy will upload (its source's prepared file), what the enqueue
        # (upload_queue._insert_and_start_queued_job) and the launch (_populate_ready) judge, not the library file's.
        from .media_info_service import with_prepared_file_languages
        item = with_prepared_file_languages(item, job.get("prepared_path"))
    return item, {
        "overrides": overrides,
        "languages": languages,
        "read_file": not unread and item.get("item_type") == "season",
        "tag": season.get("tag"),
        "source_override": season.get("source"),
        "entries": season_entries(conn, item) if item.get("item_type") == "season" else None,
    }


def _rule_result(conn: sqlite3.Connection, source: tuple[dict, dict] | None, tracker_id: str) -> str | None:
    if source is None:
        return None  # not verifiable without reading media; the enqueue check still runs
    item, options = source
    rules = rules_for_upload(conn, item, tracker_id, **options)
    return None if rules.permitido else rules.motivo


def without_catalog(conn: sqlite3.Connection, targets: list[trackers.Tracker]) -> list[str]:
    """El aviso de cada tracker de `targets` cuyo catálogo local no se ha leído nunca: en él no se mira si ya está."""
    return [i18n.t("Sin catálogo local de {tracker}: no se ha mirado si ya lo tiene.", tracker=t.nombre) for t in targets
            if not emu_catalog.catalogo_leido(conn, t)]


# Con esto en el catálogo no está claro que la copia lo mejore: se ofrece, pero no se marca sola.
_UNSETTLED = ("mixto", "sin-comparar")


def _split(conn: sqlite3.Connection, job: dict, possible: list[trackers.Tracker],
           existing: dict[tuple[int, str], int], *, unread: bool = False, memo: dict | None = None,
              ) -> tuple[list[trackers.Tracker], list[dict]]:
    """De `posibles`, a cuáles se puede subir también `job`, y una nota `{tracker, tipo, texto}` por cada uno que ya
    lo tiene (`ya_lo_tiene`), que no lo admite por sus normas (`no_admite`) o que tiene algo que la copia no mejora
    con claridad (`revisar`: ese sí se ofrece). `sin_leer`: sin releer ningún vídeo (_rule_input). `memo`:
    already_yours_on's, shared by a whole request."""
    from .external_uploads import already_yours_on
    free, notes = [], []
    local = None
    rule_source = None
    rules_prepared = False
    name = None
    for t in possible:
        if existing.get((job["library_item_id"], t.id)):  # `possible` (targets) already are the ones with a key
            continue
        outside = already_yours_on(conn, job, t.id, memo)
        if outside:
            notes.append({"tracker": t.id, "tipo": "ya_lo_tiene", "texto": outside})
            continue
        if local is None:
            local = emu_catalog.ComparisonInput(conn, job["library_item_id"])
            name = json.loads(job.get("nomenclature_snapshot_json") or "{}")
        conclusion = _conclusion(conn, job, t.id, local=local, name=name) or {}
        if conclusion.get("ya_lo_tiene"):
            notes.append({"tracker": t.id, "tipo": "ya_lo_tiene", "texto": emu_catalog.motivo_ya_lo_tiene(t)})
            continue
        if not rules_prepared:
            rule_source = _rule_input(conn, job, local.item, unread=unread)
            rules_prepared = True
        reason = _rule_result(conn, rule_source, t.id)
        if reason:
            notes.append({"tracker": t.id, "tipo": "no_admite", "texto": i18n.t("No va a {tracker}: {motivo}", tracker=t.nombre,
                                                                                motivo=reason)})
            continue
        free.append(t)
        if conclusion.get("nivel") in _UNSETTLED:
            notes.append({"tracker": t.id, "tipo": "revisar", "texto": i18n.t("En {tracker}: {texto}", tracker=t.nombre,
                                                                              texto=conclusion["texto"])})
    return free, notes


def offered(conn: sqlite3.Connection, job: dict) -> tuple[list[trackers.Tracker], list[str]]:
    """Los trackers que el detalle de una subida ofrece en «Subir también a…» (sin mirar qBittorrent: eso, al pulsar)
    y los avisos: los que ya lo tienen según su catálogo local y los ofrecidos sin catálogo."""
    if _source_reason(job) is not None:
        return [], []
    library_reason = _library_reason(conn, job)
    if library_reason:
        # Said in the detail instead of hiding the section: otherwise nothing explains why it's gone.
        return [], [library_reason]
    free, notes = _split(conn, job, targets(conn), _uploads_by_tracker(conn, [job["library_item_id"]]))
    return free, [n["texto"] for n in notes] + without_catalog(conn, free)


def _quality(job: dict) -> str | None:
    """«1080p BluRay»: la resolución y el source del nombre con que se subió."""
    name = json.loads(job.get("nomenclature_snapshot_json") or "{}")
    return " ".join(v for v in (name.get("resolution"), name.get("source")) if v) or None


def candidates(conn: sqlite3.Connection) -> list[dict]:
    """Las subidas que se pueden subir también a algún tracker, la más reciente primero: de cada elemento, la última
    completada que vale de origen, sea del tracker que sea (`origen`), con los trackers que se le ofrecen y las
    `notas` de los demás y de los que hay que revisar (_repartir)."""
    possible = targets(conn)
    if not possible:
        return []
    rows = rows_to_dicts(conn.execute(
        "SELECT * FROM upload_jobs WHERE status = 'completed' AND library_item_id IS NOT NULL "
        "ORDER BY finished_at DESC, id DESC",
    ).fetchall())
    existing = _uploads_by_tracker(conn, sorted({f["library_item_id"] for f in rows}))
    output, seen, memo = [], set(), {}
    for job in rows:
        # Una más nueva que ya no vale (sin su fichero, sin id) no tapa a otra del mismo elemento que sí.
        if job["library_item_id"] in seen or _source_reason(job) is not None:
            continue
        if _library_reason(conn, job):
            continue  # not offered; an older upload of the item whose original still matches can be
        seen.add(job["library_item_id"])
        # La lista se pide a menudo y son muchas: sin releer vídeos.
        free, notes = _split(conn, job, possible, existing, unread=True, memo=memo)
        if free:
            output.append({"job": job, "origen": tracker_del_trabajo(job), "trackers": free, "notas": notes,
                           "calidad": _quality(job)})
    return output


def _blocked(job_id: int, tracker_id: str, reason: str) -> dict:
    return {"job_id": job_id, "tracker": tracker_id, "status": "blocked", "nuevo_job_id": None, "motivo": reason}


def also_upload(conn: sqlite3.Connection, job_ids: list[int], tracker_ids: list[str],
                batch_id: str | None = None, *, partial: list | None = None, writes: dict | None = None,
                expected: dict | None = None) -> dict:
    """Encola, para cada subida completada de `job_ids` y cada tracker de `tracker_ids` que no sea el suyo, la subida a
    ese tracker con el mismo fichero. Lo que no se puede se salta con su motivo y el resto sigue. Más de una van con la
    misma etiqueta de lote; con `lote_id`, la de una petición anterior (la ventana manda más de 50 en varias).
    Devuelve {lote_id, encolados, saltados, resultados}. `partial`: a list that gets each result as it is decided, so a
    caller still has them if something raises halfway (external_uploads.also_upload); `writes`, a dict that gets
    (job id, tracker) → (the copy's id, whether its thread started) as soon as it is written, even if something raises
    right after; `expected`, job id → the source's upload_queue._COPY_SOURCE_STATE as the caller recorded it: a source
    that no longer has it (another request adopted it again) is blocked, so no copy goes from a version not chosen."""
    job_ids = list(dict.fromkeys(int(i) for i in job_ids))
    tracker_ids = list(dict.fromkeys(tracker_ids))
    if not job_ids or not tracker_ids:
        raise AlsoUploadRejected([i18n.t("Elige al menos una subida y un tracker.")])
    if len(job_ids) > MAX_BATCH_ITEMS:
        raise AlsoUploadRejected([i18n.t("Como mucho {n} subidas a la vez.", n=MAX_BATCH_ITEMS)])
    unable = [m for t in tracker_ids if (m := _tracker_reason(conn, t))]
    if unable:
        raise AlsoUploadRejected(unable)

    from .upload_execution import get_upload_job
    from .upload_queue import _COPY_SOURCE_STATE, queue_copia_a_otro_tracker

    sources = {i: get_upload_job(i, conn=conn) for i in job_ids}
    # The version the caller chose, or none: the enqueue then checks the source still is what was read here.
    moved = {i for i, state in (expected or {}).items()
             if sources.get(i) and tuple(sources[i].get(c) for c in _COPY_SOURCE_STATE) != tuple(state)}
    # A su propio tracker no se sube «también»: con todos los trackers marcados, esos pares no cuentan.
    pairs = [(i, t) for i in job_ids for t in tracker_ids if not sources[i] or t != tracker_del_trabajo(sources[i]).id]
    if not pairs:
        raise AlsoUploadRejected([i18n.t("Elige un tracker distinto del de esas subidas.")])
    # Read once: one whose original changed is blocked below without asking qBittorrent, and stays blocked for the
    # whole request even if its file comes back meanwhile (it was never asked about).
    changed = {i: _library_reason(conn, j) for i, j in sources.items() if j and _source_reason(j) is None}
    changed.update((i, i18n.t("La subida #{job_id} cambió mientras se encolaba: vuelve a intentarlo.", job_id=i))
                   for i in moved)
    valid = {i: j for i, j in sources.items() if _source_reason(j) is None and not changed.get(i)}
    # Una sola lectura de qBittorrent para todas: el torrent de origen tiene que estar entero con ese contenido.
    in_qbit = seeding_qbit.completo_en_qbit(
        conn, {j["prepared_path"]: tracker_del_trabajo(j).nombre for j in valid.values()}) if valid else {}
    # An upload made outside eMuwarr, and every copy coming from it, goes with that very torrent's pieces: required
    # whole at that file on purpose, for a copy too, although its launch could also try the .torrent of an upload of
    # the chain (consultas.base_desde_para): the base never depends on a tracker answering, and what is checked here
    # is what the launch tries first.
    from .external_uploads import adopted_of, already_yours_on
    roots = {i: root for i, j in valid.items() if (root := adopted_of(conn, j))}
    adopted_gone: dict[int, str] = {}
    # One index of the list completo_en_qbit has just read, for every adopted file at once.
    seeded = seeding_qbit.content_infohashes_by_path(conn, {valid[i]["prepared_path"] for i in roots})
    for i, root in roots.items():
        j, adopted = valid[i], root["adoptada_qbit_hash"]
        if not in_qbit.get(j["prepared_path"]) and adopted not in seeded.get(j["prepared_path"], []):
            adopted_gone[i] = i18n.t(
                "qBittorrent ya no siembra entero el torrent {hash}… de la subida hecha fuera de eMuwarr con «{name}»: "
                "la copia necesita sus mismas piezas.", hash=adopted[:8], name=os.path.basename(j["prepared_path"]))
    existing = _uploads_by_tracker(conn, sorted({j["library_item_id"] for j in valid.values()}))
    batch_id = batch_id or (new_batch_id() if len(pairs) > 1 else None)
    memo: dict = {("adopted", i): roots.get(i) for i in valid}  # already_yours_on's: each chain walked once

    results: list[dict] = partial if partial is not None else []
    for job_id, tracker_id in pairs:
        source = sources[job_id]
        reason = (_source_reason(source) or changed.get(job_id) or _library_reason(conn, source)
                  or in_qbit.get(source["prepared_path"]) or adopted_gone.get(job_id)
                  or _target_reason(conn, source, tracker_id, existing)
                  or already_yours_on(conn, source, tracker_id, memo)
                  or _catalog_reason(conn, source, tracker_id))
        if reason:
            results.append(_blocked(job_id, tracker_id, reason))
            continue
        slot: list = []  # [the copy's id, True once its thread started]
        try:
            r = queue_copia_a_otro_tracker(conn, source, tracker_id, lote_id=batch_id, written=slot)
        finally:
            if slot and writes is not None:
                writes[(job_id, tracker_id)] = (slot[0], len(slot) > 1)
        conn.commit()
        new = r.get("job") if r.get("status") == "queued" else None
        if new is None:
            results.append(_blocked(job_id, tracker_id, "; ".join(r.get("errors") or []) or i18n.t("No se pudo encolar.")))
            continue
        existing[(source["library_item_id"], tracker_id)] = new["id"]
        results.append({"job_id": job_id, "tracker": tracker_id, "status": "queued", "nuevo_job_id": new["id"],
                        "motivo": None})
    enqueued = sum(1 for r in results if r["status"] == "queued")
    return {"lote_id": batch_id if enqueued else None, "encolados": enqueued,
            "saltados": len(results) - enqueued, "resultados": results}


__all__ = ["AlsoUploadRejected", "targets", "offered", "without_catalog", "candidates", "also_upload"]

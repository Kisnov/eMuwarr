"""Lectura de trabajos de subida (get/list/count), validación previa al arranque y construcción del comando de Uploadrr."""
from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import secrets
import sys
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None  # type: ignore[assignment]
from typing import Any, Iterator

from ...database import get_setting_canonical, row_to_dict, rows_to_dicts
from ...i18n import t
from ..upload_states import PREPARATORY_STATUSES
from ..uploadrr_events import (events_path, reads_tracker_files, supports_config, supports_events,
                               supports_several_base_sources)
from ..uploadrr_contract import (
    RUNTIME_EMU,
    build_uploadrr_emu_command,
    get_runtime_settings,
    motivo_formato_no_subible,
    render_command_preview,
)
from .. import trackers
from ..settings import key_withheld
from .comun import _get_db_conn
from .config import ruta_config, ruta_descripcion, tracker_files_path

logger = logging.getLogger(__name__)


def get_upload_job(job_id: int, conn=None) -> dict | None:
    own = conn is None
    conn = conn or _get_db_conn()
    try:
        row = conn.execute("SELECT * FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
        return row_to_dict(row)
    finally:
        if own:
            conn.close()


# Una fila es la punta de su cadena de reintentos si ninguna otra la reintenta (la misma regla que
# upload_queue._find_latest_job_for_item, which also skips preparatory rows that retry nothing). Siempre sobre toda
# la tabla: un intento posterior de otro lote o suelto también la deja atrás.
CONDICION_PUNTA = "id NOT IN (SELECT retry_of_job_id FROM upload_jobs WHERE retry_of_job_id IS NOT NULL)"


def _upload_jobs_where(filters: dict) -> tuple[str, list[Any]]:
    conditions = []
    params: list[Any] = []

    # Un estado o varios separados por coma («running,preparing»).
    estados = [e.strip() for e in (filters.get("status") or "").split(",") if e.strip()]
    if estados:
        conditions.append(f"status IN ({','.join('?' * len(estados))})")
        params.extend(estados)

    if filters.get("hide_preparatory"):
        # No son subidas, y filtrados después ocuparían sitio en la página.
        ocultos = sorted(PREPARATORY_STATUSES)
        conditions.append(f"status NOT IN ({','.join('?' * len(ocultos))})")
        params.extend(ocultos)

    search = filters.get("search")
    if search:
        conditions.append("title LIKE ?")
        params.append(f"%{search}%")

    library_item_id = filters.get("library_item_id")
    if library_item_id is not None:
        conditions.append("library_item_id = ?")
        params.append(library_item_id)

    request_item_id = filters.get("request_item_id")
    if request_item_id is not None:
        conditions.append("request_item_id = ?")
        params.append(request_item_id)

    tracker = filters.get("tracker")
    if tracker:
        conditions.append("tracker = ?")
        params.append(tracker)

    if filters.get("sin_trailer"):
        # El aviso de Subidas: las que salieron sin tráiler y nadie ha dicho todavía que lo puso a mano.
        conditions.append("trailer_estado = 'falta'")

    lote_id = filters.get("lote_id")
    if lote_id:
        # Solo la punta de cada cadena: un elemento del lote es su último intento, así que la lista, el «N de M»
        # y el resumen del lote cuentan lo mismo (services/batches.py usa la misma condición).
        conditions.append(f"lote_id = ? AND {CONDICION_PUNTA}")
        params.append(lote_id)

    return (f"WHERE {' AND '.join(conditions)}" if conditions else ""), params


def list_upload_jobs(filters: dict | None = None, conn=None) -> list[dict]:
    """List upload jobs with optional filters: status, hide_preparatory, limit, offset, search."""
    own = conn is None
    conn = conn or _get_db_conn()
    try:
        filters = filters or {}
        where, params = _upload_jobs_where(filters)
        limit = int(filters.get("limit", 200))
        offset = int(filters.get("offset", 0))

        rows = conn.execute(
            f"SELECT * FROM upload_jobs {where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
            params + [limit, offset],
        ).fetchall()
        return rows_to_dicts(rows)
    finally:
        if own:
            conn.close()


def count_upload_jobs(filters: dict | None = None, conn=None) -> int:
    """Cuántas subidas cumplen los mismos filtros que list_upload_jobs, sin límite: el «M» de «N de M»."""
    own = conn is None
    conn = conn or _get_db_conn()
    try:
        where, params = _upload_jobs_where(filters or {})
        return conn.execute(f"SELECT COUNT(*) FROM upload_jobs {where}", params).fetchone()[0]
    finally:
        if own:
            conn.close()


def validate_upload_job_start(job_id: int, conn=None) -> dict:
    """Validate all preconditions for starting a job. Returns {valid, errors, warnings, job}."""
    own = conn is None
    conn = conn or _get_db_conn()
    errors: list[str] = []
    warnings: list[str] = []
    try:
        job = get_upload_job(job_id, conn=conn)
        if not job:
            return {"valid": False, "errors": [t("Job {job_id} no encontrado.", job_id=job_id)], "warnings": [], "job": None}

        status = job.get("status", "")
        if status in ("running",):
            errors.append(t("El job ya está en ejecución (status={status}).", status=status))
        elif status in ("completed",):
            errors.append(t("El job ya está completado. Crea un nuevo preflight para reintentar."))
        elif status in ("blocked", "failed"):
            errors.append(t("El job está en estado {status}. Crea un nuevo preflight.", status=status))
        elif status in ("cancelled",):
            errors.append(t("El job fue cancelado. Crea un nuevo preflight para reintentar."))
        elif status != "ready":
            errors.append(t("El job no está listo (status={status}). Solo se puede iniciar desde 'ready'.", status=status))

        prepared = job.get("prepared_path")
        source = job.get("source_path") or job.get("path") or ""

        active_path = prepared or source
        if not active_path:
            errors.append(t("No hay ruta de archivo registrada en el job."))
        else:
            from ..upload_folder import in_uploads_folder
            p = Path(active_path)
            if not p.exists():
                errors.append(t("El archivo no existe en disco: {path}", path=active_path))
            elif p.is_symlink() and not in_uploads_folder(active_path):
                # Los de la carpeta de subidas sí valen: con /config y /data en
                # montajes distintos no cabe un enlace duro y se hace simbólico.
                errors.append(t("El archivo es un symlink y no puede usarse: {path}", path=active_path))
            elif p.is_dir():
                # A season pack's prepared_path is the shared hardlink folder,
                # not a single file — nothing more to check here (each
                # episode inside it was already validated during the
                # queue's own integrity/nomenclature/remux stages).
                pass
            elif not p.is_file():
                errors.append(t("La ruta no es un archivo regular: {path}", path=active_path))
            elif motivo := motivo_formato_no_subible(active_path):
                errors.append(motivo)

        # Un reintento por CLI arranca aquí sin pasar por la cola: una calidad que ningún tracker acepta también bloquea.
        # Esa calidad es la del fichero que tiene ahora la biblioteca: si ya no es el preparado, no vale.
        from ..upload_checks import copia_no_subible_de
        from ..upload_queue import original_cambiado
        if original_cambiado(conn, job):
            errors.append(t("La biblioteca tiene otro archivo desde que se preparó esta subida: vuelve a crearla."))
        elif job.get("library_item_id") and (motivo := copia_no_subible_de(conn, job["library_item_id"])[0]):
            errors.append(motivo)

        # Falls back to the bundled runtime's own default the same way
        # get_runtime_settings() always does — it needs no configuration.
        uploadrr_path = get_runtime_settings(conn)["uploadrr_path"]
        if not uploadrr_path:
            errors.append(t("Ruta de Uploadrr no configurada (uploadrr.path)."))
        else:
            script = Path(uploadrr_path) / "upload.py"
            if not script.exists():
                errors.append(t("Script de Uploadrr no encontrado: {script}", script=script))

        destino = tracker_del_trabajo(job)
        if not trackers.tiene_clave(conn, destino):
            errors.append(trackers.pause_reason(conn, destino)
                          or t("API key de {tracker} no configurada.", tracker=destino.nombre))
        elif base_reason := base_only_in_withheld(job, conn, uploadrr_path):
            errors.append(base_reason)

        tmdb_key = get_setting_canonical(conn, "tmdb.api_key")
        if not tmdb_key:
            warnings.append(t("API key de TMDb no configurada."))

        if prepared:
            pass  # good
        elif source:
            warnings.append(t("Nomenclatura no aplicada: se usaría el archivo original."))

        return {"valid": len(errors) == 0, "errors": errors, "warnings": warnings, "job": job}
    finally:
        if own:
            conn.close()


def tracker_del_trabajo(job: dict) -> trackers.Tracker:
    """El tracker al que va una subida (`upload_jobs.tracker`); las de antes de la columna, eMuwarez."""
    return trackers.obtener(job.get("tracker") or trackers.POR_DEFECTO)


def paths_with_same_content(job: dict, conn) -> list[str]:
    """`job`'s prepared path, first, and those of its item's other uploads that hold the same files, each in its
    tracker's folder (upload_folder.same_content). Also the one it was copied from («Subir también a…»), even if its
    link is gone by now: it was made from it."""
    from ..upload_folder import same_content
    mine = job.get("prepared_path")
    if not mine:
        return []
    if not job.get("library_item_id"):
        return [mine]
    others = conn.execute(
        "SELECT prepared_path, MAX(id = ?) AS source FROM upload_jobs WHERE library_item_id = ? "
        "AND prepared_path IS NOT NULL AND prepared_path != ? GROUP BY prepared_path ORDER BY MAX(id) DESC",
        (job.get("copia_de_job_id") or 0, job["library_item_id"], mine)).fetchall()
    return [mine] + [r[0] for r in others if same_content(r[0], mine) or (
        r[1] and not os.path.lexists(r[0]) and os.path.basename(r[0]) == os.path.basename(mine))]


def uploads_with_same_file(job: dict, conn) -> list[dict]:
    """Las subidas completadas del mismo elemento a otros trackers que siembran el mismo contenido de la carpeta de
    subidas (paths_with_same_content) y tienen apuntado su torrent: las que pueden dar las piezas a una subida que
    reutiliza su preparación. La de «Subir también a…» (`copia_de_job_id`) primero: es la que el usuario eligió."""
    if not job.get("prepared_path") or not job.get("library_item_id"):
        return []
    paths = paths_with_same_content(job, conn)
    return rows_to_dicts(conn.execute(
        f"SELECT * FROM upload_jobs WHERE library_item_id = ? AND prepared_path IN ({','.join('?' * len(paths))}) "
        "AND tracker != ? AND id != ? "
        "AND status = 'completed' AND result_torrent_id IS NOT NULL ORDER BY id = ? DESC, id",
        (job["library_item_id"], *paths, job.get("tracker") or trackers.POR_DEFECTO, job.get("id") or 0,
         job.get("copia_de_job_id") or 0),
    ).fetchall())


def ruta_cerrojo_tmp(uploadrr_path: str, prepared_path: str) -> Path:
    """The lock Uploadrr holds while it works on `tmp/<nombre>` (copy of `ruta_cerrojo` in
    uploadrr/src/utils/cerrojo_tmp.py: one of 4096 files picked by a hash of the name)."""
    cubo = hashlib.sha256(nombre_en_tmp(prepared_path).encode("utf-8", "surrogateescape")).hexdigest()[:3]
    return Path(uploadrr_path) / "tmp" / ".cerrojos" / f"{cubo}.lock"


@contextlib.contextmanager
def tmp_libre(uploadrr_path: str, prepared_path: str) -> Iterator[bool]:
    """False while an Uploadrr process works on this name's `tmp/<nombre>` (another file with the same name): the app
    must not write there then. Otherwise True, holding the lock until the block ends. Without `fcntl` or a usable
    lock file, True as before."""
    fd = None
    try:
        if fcntl is not None:
            ruta = ruta_cerrojo_tmp(uploadrr_path, prepared_path)
            with contextlib.suppress(OSError):
                if not ruta.parent.is_dir():
                    ruta.parent.mkdir(parents=True, exist_ok=True)
                    with contextlib.suppress(OSError):
                        os.chmod(ruta.parent, 0o1777)  # as Uploadrr leaves it: the CLI may run as another user
                try:
                    fd = os.open(ruta, os.O_RDWR | os.O_CREAT, 0o666)
                    with contextlib.suppress(OSError):
                        os.fchmod(fd, 0o666)
                except PermissionError:
                    fd = os.open(ruta, os.O_RDONLY)  # flock takes a read-only descriptor just the same
        if fd is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
            except OSError:
                pass
        yield True
    finally:
        if fd is not None:
            with contextlib.suppress(OSError):
                os.close(fd)  # also releases the lock


def nombre_en_tmp(prepared_path: str) -> str:
    """The `<nombre>` of Uploadrr's `tmp/<nombre>` for an upload of `prepared_path`. Uploadrr resolves the path it is
    given (src/args.py), so a file linked into the uploads folder with a symlink (uploads folder on another disk) is
    keyed by the library file's name, not the link's. Anything else, or a link whose target is gone, keeps its name."""
    ruta = Path(prepared_path)
    try:
        if ruta.is_symlink() and ruta.exists():
            return ruta.resolve().name
    except (OSError, RuntimeError):  # unreadable or a link loop: Uploadrr would not get past it either
        pass
    return ruta.name


def tmp_es_del_fichero(meta: object, prepared_path: str) -> bool:
    """Whether a `tmp/<nombre>/meta.json` Uploadrr left belongs to `prepared_path`: files of the same name share it, so
    the `path` it records must hold the same content (as `tmp_de_otro_fichero` in uploadrr/src/utils/meta.py, whose
    `--resume` wipes it otherwise). One without `path` counts only for a path that isn't a symlink."""
    from ..upload_folder import same_content
    guardada = meta.get("path") if isinstance(meta, dict) else None
    try:
        if isinstance(guardada, str) and guardada:
            return same_content(guardada, prepared_path)
        return not Path(prepared_path).is_symlink()
    except (OSError, ValueError):
        return False


def base_torrent_de(uploadrr_path: str, prepared_path: str) -> Path:
    """El BASE.torrent que Uploadrr deja en su `tmp/<nombre>` (nombre = el del fichero o carpeta que sube, resuelto)."""
    return Path(uploadrr_path) / "tmp" / nombre_en_tmp(prepared_path) / "BASE.torrent"


def base_reutilizable(uploadrr_path: str, prepared_path: str) -> bool:
    """Si Uploadrr reutilizará con --resume el BASE.torrent de `tmp/<nombre>` (torrentman.handle_torrent_creation):
    solo si su meta.json tiene marcado el paso `torrent`, que se marca después de comprobar que el fichero es un .torrent
    válido. Uno sin la marca (un `--base-desde` cortado entre escribirlo y marcarlo, un hash a medias) lo rehace.
    Ni uno de otro fichero de la biblioteca con el mismo nombre (`tmp_es_del_fichero`): el de este no se sabe."""
    base = base_torrent_de(uploadrr_path, prepared_path)
    try:
        meta = json.loads((base.parent / "meta.json").read_text(encoding="utf-8"))
        pasos = meta.get("pasos_hechos")
    except (OSError, ValueError, AttributeError):
        return False
    return (isinstance(pasos, list) and "torrent" in pasos and tmp_es_del_fichero(meta, prepared_path)
            and base.is_file())


def base_desde_para(job: dict, conn, uploadrr_path: str) -> list[str] | None:
    """The `--base-desde` sources for an upload that reuses another one's preparation to another tracker when its
    BASE.torrent is no longer usable (the maintenance deletes `tmp/<nombre>` after a few days, or it was left without
    the `torrent` mark): without one, Uploadrr would hash it again, and another piece size would make a torrent that
    is not seeded alongside the other. In order: «QBIT:<info-hash>» for each torrent qBittorrent has whole with that
    file (no tracker needed), then «<TK>:<id>» for each completed upload of that file to another tracker, so one
    tracker being down doesn't stop it. One paused or without its key is never asked (base_only_in_withheld). An Uploadrr checkout
    that takes a single TRACKER:ID gets only the first upload.
    None if not needed."""
    return _base_sources(job, conn, uploadrr_path)[0]


def base_only_in_withheld(job: dict, conn, uploadrr_path: str) -> str | None:
    """Why an upload that reuses another one's preparation can't start: only trackers paused or without key have its .torrent.
    Without it Uploadrr would hash the file again, into a torrent that may not be seeded alongside the other."""
    if not any(key_withheld(conn, tracker) for tracker in trackers.TRACKERS.values()):
        return None
    sources, withheld = _base_sources(job, conn, uploadrr_path)
    return _only_in_withheld(withheld) if withheld and not sources else None


def _only_in_withheld(withheld: list[str]) -> str:
    return t("El .torrent de la subida anterior solo está en {trackers}, en pausa o sin su clave: míralo en Configuración.",
             trackers=", ".join(withheld))


def with_current_base_sources(args: list[str], job: dict, conn, uploadrr_path: str) -> tuple[list[str], str | None]:
    """The upload's argv with the `--base-desde` sources of now, and why it can't start if only withheld trackers have
    its .torrent: one may have been paused or resumed since the command was built, while it waited its turn."""
    if not job.get("reanuda_uploadrr") or "--resume" not in args:
        return args, None
    sources, withheld = _base_sources(job, conn, uploadrr_path)
    if withheld and not sources:
        return args, _only_in_withheld(withheld)
    kept = [a for i, a in enumerate(args) if a != "--base-desde" and (i == 0 or args[i - 1] != "--base-desde")]
    after = kept.index("--resume") + 1
    return kept[:after] + [a for s in sources or [] for a in ("--base-desde", s)] + kept[after:], None


def _base_sources(job: dict, conn, uploadrr_path: str) -> tuple[list[str] | None, list[str]]:
    """base_desde_para's sources, and the names of the trackers left out of them (key_withheld)."""
    if not job.get("reanuda_uploadrr") or not uploadrr_path or not job.get("prepared_path"):
        return None, []
    from ..upload_queue import adopted_ancestor_id
    otras = uploads_with_same_file(job, conn)
    # An upload made outside eMuwarr (external_uploads._adopt_row) seeds from its own torrent. A copy that comes from
    # one (its chain of copies, adopted_ancestor_id) takes its base from that torrent (its info-hash), else from the
    # .torrent of the record or another copy of that same chain (same pieces): never a BASE.torrent left in
    # `tmp/<nombre>` by another file of the same name, nor any other torrent qBittorrent or a tracker has of it. One
    # that doesn't come from one may still take a base from such a chain (the same file; Uploadrr checks the pieces,
    # `base_no_coincide`), but only after every other upload of that file.
    root = adopted_ancestor_id(conn, job["copia_de_job_id"]) if job.get("copia_de_job_id") else None
    chain_of = {o["id"]: adopted_ancestor_id(conn, o["id"]) for o in otras}
    if root is not None:
        otras = [o for o in otras if chain_of[o["id"]] == root]
    else:
        otras = sorted(otras, key=lambda o: chain_of[o["id"]] is not None)  # stable: their order otherwise
    adoptada = None
    if root is not None:
        fila = conn.execute("SELECT adoptada_qbit_hash FROM upload_jobs WHERE id = ?", (root,)).fetchone()
        adoptada = str(fila[0]).lower() if fila and fila[0] else None
    if not adoptada and base_reutilizable(uploadrr_path, job["prepared_path"]):
        return None, []
    if not otras:
        return None, []
    fuentes, withheld = [], []
    for otra in otras:
        torrent_id = str(otra["result_torrent_id"]).strip()
        if not torrent_id.isdecimal():
            continue
        tracker = tracker_del_trabajo(otra)
        if key_withheld(conn, tracker):
            withheld.append(tracker.nombre)
        else:
            fuentes.append(f"{tracker.uploadrr}:{torrent_id}")
    withheld = list(dict.fromkeys(withheld))
    if not supports_several_base_sources(uploadrr_path):
        return fuentes[:1] or None, withheld
    if adoptada:
        return [f"QBIT:{adoptada}"] + fuentes, withheld
    from ..seeding_qbit import content_infohashes_by_path
    try:
        rutas = paths_with_same_content(job, conn)
        por_ruta = content_infohashes_by_path(conn, rutas)
        en_qbit = list(dict.fromkeys(h for r in rutas for h in por_ruta.get(r, [])))
    except Exception:  # the trackers can still give it; a defect here must not stop the upload, but is logged
        logger.exception("Subida %s: no se pudieron leer de qBittorrent los torrents del fichero", job.get("id"))
        en_qbit = []
    return [f"QBIT:{h}" for h in en_qbit[:3]] + fuentes or None, withheld


def build_uploadrr_execution_command(job: dict, conn=None, *, solo_cliente: str | None = None) -> dict:
    """Build the actual command list for subprocess. Resolves paths from settings at runtime.

    Returns {"executable": str, "args": list[str], "cwd": str, "command_preview": str,
    "timeout": int, "runtime_type": str}. Does NOT include secrets in the returned dict.

    For runtime_type=uploadrr_emu (the default), builds the real Uploadrr
    argv (-tk/-mt/-tmdb/-ua/-c/-res) via uploadrr_contract.py, using only
    prepared_path/applied_path — never the raw job "source_path" field name.

    `solo_cliente`: el id de eMuwarez para «Reenviar a qBittorrent» (ver uploadrr_contract).
    """
    own = conn is None
    conn = conn or _get_db_conn()
    try:
        runtime = get_runtime_settings(conn)
        uploadrr_path = runtime["uploadrr_path"]
        script = str(Path(uploadrr_path) / "upload.py") if uploadrr_path else ""

        prepared = job.get("prepared_path")
        source = job.get("source_path") or job.get("path") or ""
        active_path = prepared or source
        using_prepared = bool(prepared)

        preflight_raw = job.get("uploadrr_command_json")
        cmd_data: dict = {}
        if preflight_raw:
            try:
                cmd_data = json.loads(preflight_raw)
            except Exception:
                pass

        category = cmd_data.get("category") or "movie"
        tmdb_id = cmd_data.get("tmdb_id") or job.get("tmdb_id")
        resolution = cmd_data.get("resolution") or ""
        title = cmd_data.get("title") or job.get("title") or "Sin título"
        season = cmd_data.get("season")
        episode = cmd_data.get("episode")

        # Los eventos solo si el checkout de Uploadrr los admite (trae su contrato); si no, se lanza como siempre.
        # A previous resend may still be reading its files after the app restarts.
        launch = job.get("id")
        if launch and solo_cliente:
            launch = f"{launch}-reenvio-{secrets.token_hex(16)}"
        eventos = None
        if runtime["runtime_type"] == RUNTIME_EMU and launch and supports_events(uploadrr_path):
            eventos = str(events_path(launch))
        # Igual el config de esta subida: sin `--config` se prepara el config.yaml compartido (config.py).
        config = None
        if runtime["runtime_type"] == RUNTIME_EMU and launch and supports_config(uploadrr_path):
            config = str(ruta_config(launch))
        # And this upload's copy of the tracker files the app read: without `--tracker-files` it is not launched.
        tracker_files = None
        if runtime["runtime_type"] == RUNTIME_EMU and launch and reads_tracker_files(uploadrr_path):
            tracker_files = str(tracker_files_path(launch))
        # La descripción propia: el reenvío a qBittorrent no sube nada, no la necesita.
        descripcion_texto = None if solo_cliente else (job.get("descripcion") or "").strip() or None
        descripcion = None
        if runtime["runtime_type"] == RUNTIME_EMU and job.get("id") and descripcion_texto:
            descripcion = str(ruta_descripcion(job["id"]))

        if runtime["runtime_type"] == RUNTIME_EMU:
            python_path = runtime["python_path"] or sys.executable
            full_argv = build_uploadrr_emu_command(
                python_path=python_path,
                uploadrr_script_path=script,
                prepared_path=active_path,
                torrent_name=title if tracker_del_trabajo(job).naming == trackers.NAMING_EMU else None,
                tmdb_id=tmdb_id,
                category=category,
                resolution=resolution,
                season=season,
                episode=episode,
                release_format=cmd_data.get("release_format"),
                reanudar=bool(job.get("reanuda_uploadrr")),
                # Los decidió el paso que dejó el trabajo en 'ready' (upload_queue._marcar_lista).
                anonimo=bool(cmd_data.get("anon")),
                personal_release=bool(cmd_data.get("personal_release")),
                solo_cliente=solo_cliente,
                base_desde=None if solo_cliente else base_desde_para(job, conn, uploadrr_path),
                eventos=eventos,
                config=config,
                tracker_files=tracker_files,
                tracker=tracker_del_trabajo(job).uploadrr,
                # La guardó upload_queue._populate_ready con sus normas (tracker_rules); eMuwarez nunca la lleva.
                variante=None if tracker_del_trabajo(job).id == trackers.EMU.id else cmd_data.get("variante"),
                descripcion=descripcion,
                # The trailer pasted in the Resumen; a resend to qBittorrent uploads nothing, so no description.
                trailer=None if solo_cliente else job.get("trailer"),
                sin_buscar_duplicados=bool(job.get("subir_igualmente")),
                # Decided with the anonymity when the job got ready (upload_queue._marcar_lista); only on a tracker
                # that names the upload itself. A job readied before it carries no `tag`: no flag, as before.
                grupo=(_grupo_uploadrr(job, cmd_data, conn)
                       if tracker_del_trabajo(job).naming == trackers.NAMING_UPLOADRR else None),
            )
            executable = full_argv[0]
            args = full_argv[1:]
        else:
            tracker = tracker_del_trabajo(job).uploadrr
            executable = sys.executable
            args = [script, active_path, "--tracker", tracker, "--category", category]
            if tmdb_id:
                args += ["--tmdb", str(tmdb_id)]
            if resolution:
                args += ["--resolution", resolution]

        preview = render_command_preview([executable] + args)

        return {
            "executable": executable,
            "args": args,
            "cwd": uploadrr_path,
            "command_preview": preview,
            "using_prepared_path": using_prepared,
            "source_path": active_path,
            "timeout": runtime["timeout"],
            "runtime_type": runtime["runtime_type"],
            "eventos": eventos,
            "config": config,
            "tracker_files": tracker_files,
            "descripcion": descripcion,
            "descripcion_texto": descripcion_texto if descripcion else None,
            "subir_igualmente": bool(job.get("subir_igualmente")),
        }
    finally:
        if own:
            conn.close()


def _grupo_uploadrr(job: dict, cmd_data: dict, conn) -> str:
    """The `-g`/`-g0` group of a job to a tracker that names the upload itself: the one stored when it got ready, or,
    for a command stored before that (a direct retry copies it), the one of the name it applied, read from the job or,
    for a retry created before it copied the snapshot, from the job it retries."""
    if "tag" in cmd_data:
        return cmd_data["tag"] or ""
    from ..tracker_rules import uploadrr_group
    snapshot, origen, vistos = job.get("nomenclature_snapshot_json"), job.get("retry_of_job_id"), set()
    while not snapshot and origen and origen not in vistos:
        vistos.add(origen)
        fila = conn.execute("SELECT nomenclature_snapshot_json, retry_of_job_id FROM upload_jobs WHERE id = ?",
                            (origen,)).fetchone()
        if fila is None:
            break
        snapshot, origen = fila[0], fila[1]
    try:
        nombre = json.loads(snapshot or "{}") or {}
    except ValueError:
        nombre = {}
    fila = conn.execute("SELECT * FROM library_items WHERE id = ?", (job.get("library_item_id"),)).fetchone()
    return uploadrr_group(conn, dict(fila) if fila else {}, nombre.get("release_tag"))

"""Intake folder: a manual folder (services/library/carpeta.py) marked as one is watched by the
«vigilar-carpetas-entrada» task every few minutes. A file that lands in it is taken once its size and modification time
stayed the same across two checks (it was still being copied otherwise); the folder is scanned, the file is identified
(the ids in its name first, services/library/carpeta.identificar_pendientes) and checked for each target tracker of
the folder, and a notice says it is ready to upload, with a link to the wizard.

With «Subir sola» (off by default, beta) it is also queued, but only when every check is green with no warning, the
target tracker's catalog was read and has nothing of that title (a trump or a comparison that can't be made is for a
person to judge), and the title was identified by an id or by the user, never by a name-based proposal. The name
carries a provider only if the file's does. Uploadrr's own duplicate search still runs right before the upload.

What was done with each file is kept in its library row (raw_json «entrada»: state and the size:mtime it was done
for), so a restart doesn't notify again; a file that changes is looked at again. The two observations of a file's size
are kept in memory: after a restart a file waits one more check.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import sqlite3
import stat
import threading
import time
from datetime import datetime, timezone
from typing import Optional

from .. import i18n
from ..integrations.base import IntegrationError, texto_de_error
from . import trackers
from .settings import delete_setting, get_setting_raw, set_setting

logger = logging.getLogger(__name__)

SETTING_PREFIX = "carpeta_entrada."
MAX_TAG = 64
# More than this many new files of one folder in a check get one notice between them, not one each.
NOTICES_PER_FOLDER = 5
# How long a check may spend identifying what it just scanned; the rest goes to the «identificar-carpetas» task.
IDENTIFY_SECONDS = 30

# States of a file («entrada.estado»).
PREVIOUS = "previo"          # already in the folder when it became an intake folder
UNIDENTIFIED = "sin_identificar"
READY = "listo"
BLOCKED = "bloqueado"
QUEUED = "encolado"

# instance_id -> {path: (size, mtime)} seen by the previous check.
_OBSERVED: dict[int, dict[str, tuple[int, int]]] = {}
# When each folder was last seen on the device its baseline was taken on (in memory: after a restart, `activada`).
_SEEN_AT: dict[int, float] = {}
# One check at a time (the scheduled one and a «Ejecutar ahora»): two would evaluate and announce the same file.
_WATCHING = threading.Lock()
# Saving the rules, and a check's «are the rules it read still the folder's?» with what it then writes or queues: one at
# a time, so a save can't land between that check and its write (the server is one process).
_RULES = threading.RLock()


def rules_guard(needed: bool = True):
    """The intake rules' lock, for a writer outside this module. Always taken before the database's write lock."""
    return _RULES if needed else contextlib.nullcontext()

# A check that only informs: a library file is never renamed (its link in the uploads folder carries the name).
_INFORMATIVE_SKIPS = frozenset({"renameable"})


def _default_rules() -> dict:
    # «base_pendiente»: what the folder holds hasn't been recorded as already there yet (it just became an intake
    # folder, or now points elsewhere); the next check scans it and does that instead of announcing anything.
    # «generacion» goes up with every save and path change: a check acts only on the rules it read if they still stand.
    # «activada»: when it became an intake folder (or moved); a file last written before that never goes up alone.
    # «dispositivo»: the folder root's [device, inode] when its baseline was taken. Another one means a share was
    # mounted there (or mounted again; a bind mount of the same filesystem keeps the device but brings another
    # directory): what shows up then isn't new by itself (`_share_changed`).
    return {"enabled": False, "trackers": [trackers.POR_DEFECTO], "tag": "", "anonymous": False, "auto_upload": False,
            "base_pendiente": False, "generacion": 0, "activada": 0, "dispositivo": None}


def _key(instance_id: int) -> str:
    return f"{SETTING_PREFIX}{int(instance_id)}"


def _absent_key(instance_id: int) -> str:
    """Files listed when it became an intake folder that the library didn't have yet at the first check (unreadable
    for a moment): they are marked as already there when they turn up."""
    return f"{SETTING_PREFIX}{int(instance_id)}.ausentes"


def _jobs_key(instance_id: int) -> str:
    """The jobs «Subir sola» queued from this folder that may still be waiting: a move or a deletion cancels them even
    once the library dropped their row (the file went away), which takes the mark that names them with it."""
    return f"{SETTING_PREFIX}{int(instance_id)}.trabajos"


def _batches_key(instance_id: int) -> str:
    """The batch ids of this folder's queuing attempts that may still have jobs waiting, stored before each attempt
    queues anything: a move or a deletion finds those jobs by them even when nothing else about the attempt was kept
    (its job ids couldn't be stored and the library dropped the file's row)."""
    return f"{SETTING_PREFIX}{int(instance_id)}.lotes"


def _stored_batches(conn: sqlite3.Connection, instance_id: int) -> list[str]:
    try:
        stored = json.loads(get_setting_raw(conn, _batches_key(instance_id)) or "[]")
    except ValueError:
        return []
    return [b for b in stored if isinstance(b, str) and b] if isinstance(stored, list) else []


def _stored_jobs(conn: sqlite3.Connection, instance_id: int) -> list[int]:
    try:
        stored = json.loads(get_setting_raw(conn, _jobs_key(instance_id)) or "[]")
    except ValueError:
        return []
    return [j for j in stored if isinstance(j, int) and not isinstance(j, bool)] if isinstance(stored, list) else []


def _by_date_key(instance_id: int) -> str:
    """Files counted as new at the first check only by when they appeared (no list could be taken when it was turned
    on): announced, never uploaded alone, since a changed ctime doesn't prove a file is new."""
    return f"{SETTING_PREFIX}{int(instance_id)}.por_fecha"


def _paths(conn: sqlite3.Connection, key: str) -> set[str]:
    try:
        listed = json.loads(get_setting_raw(conn, key) or "[]")
    except (TypeError, ValueError):
        listed = []
    return {p for p in listed if isinstance(p, str)} if isinstance(listed, list) else set()


def _store_paths(conn: sqlite3.Connection, key: str, paths: set[str]) -> None:
    if paths:
        set_setting(conn, key, json.dumps(sorted(paths)))
    else:
        delete_setting(conn, key)


def _absent(conn: sqlite3.Connection, instance_id: int) -> dict[str, Optional[list]]:
    """Listed when it was turned on, not in the library yet: path -> the identity it had then (None: not known; an
    older plain list of paths)."""
    try:
        stored = json.loads(get_setting_raw(conn, _absent_key(instance_id)) or "{}")
    except (TypeError, ValueError):
        return {}
    if isinstance(stored, list):
        return {p: None for p in stored if isinstance(p, str)}
    if not isinstance(stored, dict):
        return {}
    return {p: (i if isinstance(i, list) else None) for p, i in stored.items() if isinstance(p, str)}


def _store_absent(conn: sqlite3.Connection, instance_id: int, paths: dict[str, Optional[list]]) -> None:
    if paths:
        set_setting(conn, _absent_key(instance_id), json.dumps(paths, sort_keys=True))
    else:
        delete_setting(conn, _absent_key(instance_id))


def _base_key(instance_id: int) -> str:
    """The files the folder held when it became an intake folder (or moved): only those count as already there."""
    return f"{SETTING_PREFIX}{int(instance_id)}.base"


def snapshot(url: str) -> Optional[dict[str, Optional[list[int]]]]:
    """The videos a folder holds right now, read before any lock or transaction (it walks the disk), each with what
    tells that file apart from another put at its path later (`_identity`; None when it can't be read right now: it is
    still there). Empty only for a folder that holds something else (a file, a subfolder): it is there and readable.
    None when it can't be read or holds nothing at all, which is also what an unmounted share looks like: no list (an
    empty one would make everything on a share that comes back new, and upload it alone). The first check then goes by
    when each file appeared instead (`_store_base`)."""
    from .library.carpeta import _videos, ruta_de_carpeta
    try:
        root = ruta_de_carpeta(url)
        # Also every video name, whether or not it could be stat'ed right now: one that fails for a moment is still
        # there, and left out of the list it would count as new (and go up alone).
        found = sorted(set(_videos(root)) | _video_names(root))
        if found:
            return {path: _identity(path) for path in found}
        with os.scandir(root) as entries:
            return {} if any(True for _ in entries) else None
    except (OSError, IntegrationError, ValueError):
        return None


def _identity(path: str) -> Optional[list[int]]:
    """Inode, size and modification time (ns) of the file at `path`, or None when it can't be read."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return [int(st.st_ino), int(st.st_size), int(st.st_mtime_ns)]


def _same_file(then: Optional[list], now: Optional[list]) -> bool:
    """Whether the file listed (`then`) is still the one at its path (`now`). Can't tell (not read then or now, an older
    list): it is. Another file is a new inode with another size or time: an edit in place (track tags) keeps the inode,
    and a share mounted again can renumber inodes but keeps sizes and times."""
    if then is None or now is None or len(then) != 3:
        return True
    return then[0] == now[0] or then[1:] == now[1:]


def _video_names(root: str) -> set[str]:
    """Like the library's walk (`_videos`, same folders skipped), without asking whether each entry is a file."""
    from .full_disc import DISC_FOLDERS
    from .library.carpeta import _RE_MUESTRA, EXTENSIONES_VIDEO
    from .upload_folder import uploads_roots
    uploads = {os.path.realpath(r) for r in uploads_roots()}

    def fail(exc: OSError) -> None:
        raise exc
    found = set()
    for folder, subfolders, files in os.walk(root, onerror=fail):
        # A disc's own folders are left to `_videos`, which takes its main stream (and walks one merely named so).
        subfolders[:] = [d for d in subfolders if not d.startswith(".") and not _RE_MUESTRA.search(d)
                         and d not in DISC_FOLDERS and os.path.realpath(os.path.join(folder, d)) not in uploads]
        found.update(os.path.join(folder, name) for name in files
                     if os.path.splitext(name)[1].lower() in EXTENSIONES_VIDEO and not name.startswith(".")
                     and not _RE_MUESTRA.search(name))
    return found


def _store_base(conn: sqlite3.Connection, instance_id: int, present: Optional[dict],
                device: Optional[list] = None) -> None:
    """With a list (`snapshot`), those files as they were then. Without a list (`present` None), the moment it started: the first check counts as new only a file whose entry
    appeared in the folder after it (its ctime), so one dropped into an empty folder before that check is still new,
    while the files of a share that was unmounted then keep their old ctime and count as already there. `device`: the
    root's identity (`_device`) read just before the list; a share mounted before the first check makes the list
    another disk's, and that check goes by date instead (`_take_baseline`).
    With either, the folder's videos the library was holding then (`_held`, «retenidos»): their storage can be back
    before the first check, whose scan makes them look like any other. Also those the library had and the list (if any)
    didn't see, which its last scan still saw. A list that saw none of the folder's videos while
    some were held was taken during the outage: by date too."""
    from .instances import get_instance
    instance = get_instance(conn, instance_id)
    inside = os.path.join(os.path.normpath(instance.url.strip()), "") if instance else ""   # after a move, others may be left
    held = {p: ident for p, ident in _held(conn, instance_id).items() if p.startswith(inside)}
    value = ({"desde": time.time()} if present is None or (held and not present)
             else {"ficheros": present, "dispositivo": device})
    held.update({p: ident for p, ident in _held(conn, instance_id, every=True).items()
                 if p.startswith(inside) and p not in (present or {})})
    if held:
        value["retenidos"] = held
    set_setting(conn, _base_key(instance_id), json.dumps(value))


def _appeared_after(path: str, since: float) -> bool:
    # The link itself, not its target: when the entry was put in the folder. Unreadable: as if it was already there.
    try:
        return os.lstat(path).st_ctime > since
    except OSError:
        return False


def get_rules(conn: sqlite3.Connection, instance_id: int) -> dict:
    """The folder's rules, with the defaults for what is missing or unreadable."""
    rules = _default_rules()
    try:
        stored = json.loads(get_setting_raw(conn, _key(instance_id)) or "{}")
    except (TypeError, ValueError):
        stored = {}
    if isinstance(stored, dict):
        rules.update({k: v for k, v in stored.items() if k in rules})
    if not isinstance(stored, dict) or "trackers" not in stored:
        rules["trackers"] = [trackers.default_among(trackers.para_subir(conn)).id]
    if not isinstance(rules["generacion"], int):
        rules["generacion"] = 0
    device = rules["dispositivo"]
    if not (isinstance(device, list) and len(device) == 2
            and all(isinstance(n, int) and not isinstance(n, bool) for n in device)):
        rules["dispositivo"] = None
    rules["trackers"] = [t for t in rules["trackers"] if isinstance(t, str) and t in trackers.TRACKERS] if isinstance(
        rules["trackers"], list) else []
    return rules


def validate_rules(rules: dict) -> dict:
    """The rules to store, or ValueError with what is wrong."""
    targets = list(dict.fromkeys(rules.get("trackers") or []))
    unknown = [t for t in targets if t not in trackers.TRACKERS]
    if unknown:
        raise ValueError(i18n.t("Tracker desconocido: {tracker}.", tracker=unknown[0]))
    tag = (rules.get("tag") or "").strip()
    if any(c in tag for c in "/\\") or len(tag) > MAX_TAG:
        raise ValueError(i18n.t("El grupo no puede tener / ni \\ ni pasar de {n} caracteres", n=MAX_TAG))
    enabled = bool(rules.get("enabled"))
    if enabled and not targets:
        raise ValueError(i18n.t("Elige al menos un tracker para la carpeta de entrada"))
    return {"enabled": enabled, "trackers": targets, "tag": tag, "anonymous": bool(rules.get("anonymous")),
            "auto_upload": bool(rules.get("auto_upload"))}


MOVE_RETRIES = 3   # reads of the folder when turning it on, if it keeps moving meanwhile


def save_rules(conn: sqlite3.Connection, instance_id: int, rules: dict) -> dict:
    """Stores the folder's rules. Turning it into an intake folder makes the next check record what it holds then as
    already there (scanned first, so a file the library hasn't seen yet counts too), so only what arrives from now on
    is announced. LookupError if it isn't a manual folder."""
    from .instances import get_instance
    new = validate_rules(rules)
    # What is there at the moment it is turned on, read before the lock: a file that arrives before the first check
    # is new. If the folder moves while it is read, it is read again at the new path (a few times at most).
    for attempt in range(MOVE_RETRIES):
        before = get_instance(conn, instance_id)
        present = device_then = None
        if new["enabled"] and before is not None and before.type == "carpeta":
            device_then = root_identity(before.url)
            present = snapshot(before.url)
        with _RULES:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")   # read and write in one go, also against a writer without this lock
            instance = get_instance(conn, instance_id)   # inside: a folder deleted meanwhile gets no rules back
            if instance is None or instance.type != "carpeta":
                conn.rollback()
                raise LookupError(i18n.t("La carpeta de entrada solo se puede activar en una carpeta manual"))
            current = get_rules(conn, instance_id)
            starts = new["enabled"] and (not current["enabled"] or bool(current["base_pendiente"]))
            moved = before is None or instance.url != before.url
            if starts and not current["base_pendiente"] and moved and attempt + 1 < MOVE_RETRIES:
                conn.rollback()
                continue   # its list would be of the old path: read the new one
            new["generacion"] = current["generacion"] + 1
            new["activada"] = time.time() if starts and not current["base_pendiente"] else current["activada"]
            new["dispositivo"] = None if starts else current["dispositivo"]   # a new baseline records its own
            if new["enabled"]:
                new["base_pendiente"] = starts
                if starts:
                    _OBSERVED.pop(instance_id, None)
                    if current["base_pendiente"]:
                        pass   # the list taken when that started (or by the move) stands
                    elif not moved:
                        _store_base(conn, instance_id, present, device_then)
                    else:
                        # Still moving after every try: no list, so the first check goes by when each file appeared.
                        _store_base(conn, instance_id, None)
            set_setting(conn, _key(instance_id), json.dumps(new, sort_keys=True))
            conn.commit()
            break
    return new


def folder_moved(conn: sqlite3.Connection, instance_id: int, present: Optional[dict] = None,
                 device: Optional[list] = None) -> None:
    """The folder now points at another path: what was already there (`present`, read by the caller before its
    transaction) is recorded as such by the next check, like when it became an intake folder, instead of being
    announced (or uploaded) as new. Does NOT commit."""
    with _RULES:
        rules = get_rules(conn, instance_id)
        _OBSERVED.pop(int(instance_id), None)
        _SEEN_AT.pop(int(instance_id), None)
        if rules["enabled"]:
            _store_base(conn, instance_id, present, device)
            set_setting(conn, _key(instance_id), json.dumps(
                {**rules, "base_pendiente": True, "generacion": rules["generacion"] + 1, "activada": time.time(),
                 "dispositivo": None},
                sort_keys=True))


def cancel_on_move(conn: sqlite3.Connection, instance_id: int) -> list[int]:
    """The jobs «Subir sola» queued for this folder's files that haven't started yet, cancelled in the caller's
    transaction (the move's): another file at the new path can take over that library row, and the job would upload it
    on the old file's approval. Only this folder's own attempts (their batch id, `lote`), never a job the user queued,
    and only from 'queued' in one write, so one a worker took meanwhile is left alone. Does NOT commit: the caller hands
    the result to `after_move_cancelled` once it has."""
    from .upload_states import asignacion_etapa_parada
    now = datetime.now(timezone.utc).isoformat()
    stop, stop_params = asignacion_etapa_parada()
    cancelled: list[int] = []
    for row in _files(conn, instance_id):
        mark = _raw(row).get("entrada") or {}
        own = _own_jobs(mark)
        batch = _attempt_batch(mark)
        if own:
            # The jobs the attempt itself created, even one the queue linked to an earlier failure of the item.
            found = conn.execute(
                f"SELECT id FROM upload_jobs WHERE library_item_id = ? AND status = 'queued' AND id IN "
                f"({','.join('?' * len(own))})", (row["id"], *own)).fetchall()
        elif batch:
            # Its ids not stored yet (or an older mark): its batch's, never the user's retry of one of them.
            found = conn.execute(f"SELECT id FROM upload_jobs WHERE library_item_id = ? AND {_OWN_IN_BATCH} AND status"
                                 " = 'queued'", (row["id"], batch, batch)).fetchall()
        else:
            continue
        for job in found:
            cur = conn.execute(
                f"UPDATE upload_jobs SET status = 'cancelled', stage = 'cancelled', finished_at = ?, updated_at = ?, "
                f"{stop} WHERE id = ? AND status = 'queued'", (now, now, *stop_params, job["id"]))
            if cur.rowcount:
                cancelled.append(job["id"])
    # Those whose row the library dropped meanwhile (their mark went with it): by the ids stored when they were queued.
    for job_id in _stored_jobs(conn, instance_id):
        cur = conn.execute(
            f"UPDATE upload_jobs SET status = 'cancelled', stage = 'cancelled', finished_at = ?, updated_at = ?, "
            f"{stop} WHERE id = ? AND status = 'queued'", (now, now, *stop_params, job_id))
        if cur.rowcount:
            cancelled.append(job_id)
    # And by the attempts' batch ids, stored before they queued: never a retry the user made of one of them.
    for batch in _stored_batches(conn, instance_id):
        for job in conn.execute(f"SELECT id FROM upload_jobs WHERE {_OWN_IN_BATCH} AND status = 'queued'",
                                (batch, batch)).fetchall():
            cur = conn.execute(
                f"UPDATE upload_jobs SET status = 'cancelled', stage = 'cancelled', finished_at = ?, updated_at = ?, "
                f"{stop} WHERE id = ? AND status = 'queued'", (now, now, *stop_params, job["id"]))
            if cur.rowcount:
                cancelled.append(job["id"])
    delete_setting(conn, _jobs_key(instance_id))
    delete_setting(conn, _batches_key(instance_id))
    return cancelled


def after_move_cancelled(conn: sqlite3.Connection, folder: str, jobs: list[int]) -> None:
    """After the move's (or the deletion's) commit: what `cancel_on_move` cancelled leaves the queue and the UI hears of it."""
    from .batches import notify_if_its_batch_finishes
    from .events import EVENT_UPLOAD_STATUS, publish
    from .request_readiness import refresh_after_upload
    from .upload_execution import append_upload_log
    from .upload_queue import retirar_de_la_cola
    message = i18n.t("Cancelada: la carpeta de entrada cambió de ruta o se borró antes de que empezara.")
    steps = (("cola", lambda j: retirar_de_la_cola(j)),
             ("registro", lambda j: append_upload_log(j, "info", message, stream="system", conn=conn)),
             ("evento", lambda j: publish(EVENT_UPLOAD_STATUS, {"job_id": j, "status": "cancelled",
                                                                 "stage": "cancelled"})),
             ("peticiones", lambda j: refresh_after_upload(j)),
             # «Una por lote»: this may have been the batch's last live job.
             ("lote", lambda j: notify_if_its_batch_finishes(j)))
    for job_id in jobs:
        logger.info("Carpeta de entrada «%s»: la carpeta cambió de ruta o se borró; se cancela la subida %s que "
                    "encoló sola", folder, job_id)
        for name, step in steps:
            try:
                step(job_id)
            except Exception:   # noqa: BLE001 - the row is cancelled already; each step stands on its own
                logger.exception("Carpeta de entrada «%s»: la subida %s, cancelada, no pudo completar el paso «%s»",
                                 folder, job_id, name)


def _attempt_batch(mark: dict) -> Optional[str]:
    """The batch id of the mark's queuing attempt (the one under way while it is being queued): its jobs are the ones
    carrying it (`lote_id`)."""
    batch = mark.get("encolando_lote") if mark.get("encolando") else mark.get("lote")
    return batch if isinstance(batch, str) and batch else None


# A batch's jobs that the attempt itself created: not a retry of another job of that same batch, which the user asked
# for (a retry keeps its original's batch). One the queue linked to an earlier failure of the item, from before the
# attempt, is still the attempt's own.
_OWN_IN_BATCH = ("lote_id = ? AND (retry_of_job_id IS NULL OR retry_of_job_id NOT IN "
                 "(SELECT id FROM upload_jobs WHERE lote_id = ?))")


def _own_jobs(mark: dict) -> list[int]:
    return [int(j) for j in mark.get("trabajos") or [] if isinstance(j, int) and not isinstance(j, bool)]


def _still_stands(conn: sqlite3.Connection, instance_id: int, rules: dict) -> bool:
    """Whether the rules a check read are still the folder's (not saved or moved since) and the folder is on."""
    from .instances import get_instance
    instance = get_instance(conn, instance_id)
    current = get_rules(conn, instance_id)
    return bool(instance and instance.enabled and current["enabled"]
                and current["generacion"] == rules.get("generacion", 0))


def _scan(conn: sqlite3.Connection, instance_id: int) -> None:
    """Scans the folder. Videos it can't see now and holds back (library.RemovalsHeld: kept as Faltante until the user
    confirms removing them in Instancias, which the sync's note says) don't stop the check: the rest was scanned."""
    from .library import RemovalsHeld, sync_instance_con_candado
    try:
        sync_instance_con_candado(conn, instance_id)
    except RemovalsHeld:
        pass


def _take_baseline(conn: sqlite3.Connection, instance, rules: dict) -> None:
    """Scans the folder and marks every file in it as already there; then the rules no longer ask for it, unless they
    were saved or the folder moved meanwhile (that edit stands, and the next check takes the baseline again)."""
    from .library import _sin_sincronizar
    from .library.carpeta import ruta_de_carpeta
    scanned_on = _device(ruta_de_carpeta(instance.url, conn))
    if scanned_on is None:
        return   # unreadable root: no point scanning it (the same wait as below)
    _scan(conn, instance.id)
    device = _device(ruta_de_carpeta(instance.url, conn))   # again after the scan: a share mounted meanwhile shows here
    if device is None or device != scanned_on:
        # The root can't be read right now (a share dropping): a baseline without its identity couldn't tell a share
        # mounted later. Or it changed during the scan: the rows may be the disk's under the share. It waits for a
        # check that reads the same root before and after.
        return
    stored_base = get_setting_raw(conn, _base_key(instance.id))
    since = _base_since(conn, instance.id)
    listed = _listed(conn, instance.id)
    held_then = _listed(conn, instance.id, "retenidos") or {}
    known_then = [listed or {}, held_then]   # what it saw or the library had when it was turned on
    kept, listed_on = _base_device(conn, instance.id)
    if listed is not None and kept and (listed_on is None or listed_on != device):
        # A share was mounted between the list and this check (or the list couldn't tell): the list may be of the
        # disk under it. Like without one, by when each entry appeared since it was turned on (announced, never
        # uploaded alone).
        listed, since = None, rules.get("activada") or time.time()
    measured_rows = {row["path"]: _signature(row) for row in _files(conn, instance.id)}
    if not measured_rows and _held(conn, instance.id):
        # Nothing to be seen of what the library has: its storage is out, and what comes back with it isn't new. The
        # baseline waits for it. A list taken during the outage says nothing of what was there: by date then.
        if listed == {}:
            with _RULES:
                if (_still_stands(conn, instance.id, rules)
                        and get_setting_raw(conn, _base_key(instance.id)) == stored_base):
                    set_setting(conn, _base_key(instance.id), json.dumps(
                        {"desde": rules.get("activada") or time.time(), "retenidos": held_then}))
                    conn.commit()
        return
    # Read off the disk before the locks. Without a list, when each file appeared; with one, whether each listed path
    # still holds the file listed (`_same_file`: one moved or copied over it since is new).
    appeared = ({p: _appeared_after(p, since) for p in measured_rows} if since is not None else {})
    same = {p for p, ident in listed.items() if _same_file(ident, _identity(p))} if listed is not None else set()
    same_held = {p for p, ident in held_then.items() if _same_file(ident, _identity(p))}   # back since it was turned on
    # A scan meanwhile would write its own copy of these rows over the marks; a save, its rules under this write.
    with _sin_sincronizar(), _RULES:
        if not _still_stands(conn, instance.id, rules) or get_setting_raw(conn, _base_key(instance.id)) != stored_base:
            return
        # Only the same row as measured: one a sync replaced meanwhile (another size or time) is new.
        rows = {row["path"]: _signature(row) for row in _files(conn, instance.id)}
        unchanged = {p for p, sig in rows.items() if measured_rows.get(p) == sig}
        present: Optional[set[str]] = None
        by_date: set[str] = set()
        absent: dict[str, Optional[list]] = {}
        if listed is not None:
            present = (same | same_held) & unchanged
            # Listed then but not in the library yet: marked as already there when they turn up, not announced as new.
            absent = {p: listed[p] for p in same - set(rows)}
        elif since is not None:
            # No list: what was there is what was measured as older than the moment it started. A file not measured
            # (a sync added it meanwhile) is new, like one that appeared since; neither goes up alone.
            if not rows:
                # Still nothing to go by: a share that isn't mounted yet looks just like this. The baseline waits for
                # the first files, and judges them by when they appeared then (never uploaded alone).
                return
            present = {p for p in unchanged if appeared.get(p) is False or p in same_held}
            by_date = set(rows) - present
        # So are the videos the library had then and can't be seen now, when their files come back. One it didn't have is
        # still new; without a list it may be of a share that was out then, so it is announced and never uploaded alone.
        held_now = _held(conn, instance.id)
        if listed is not None or since is not None:
            later = {p for p, ident in held_now.items()
                     if not any(p in then and _same_file(then[p], ident) for then in known_then)}
            held_now = {p: ident for p, ident in held_now.items() if p not in later}
            if listed is None:
                by_date |= later
        absent = {**{p: held_then[p] for p in same_held - set(rows)}, **held_now, **absent}
        try:
            _store_paths(conn, _by_date_key(instance.id), by_date)
            _mark_existing(conn, instance.id, present, keep_marked=_base_keeps_marks(conn, instance.id))
            _store_absent(conn, instance.id, absent)
            delete_setting(conn, _base_key(instance.id))
            current = get_rules(conn, instance.id)
            set_setting(conn, _key(instance.id), json.dumps(
                {**current, "base_pendiente": False, "dispositivo": device}, sort_keys=True))
            conn.commit()
        except BaseException:
            conn.rollback()   # all or nothing: the next check takes it again from the same list
            raise


def _listed(conn: sqlite3.Connection, instance_id: int, key: str = "ficheros") -> Optional[dict[str, Optional[list]]]:
    """The list `_store_base` kept (path: identity), or None when there is none (no list, or `desde`). `key`:
    "retenidos" for the videos held then (None in a base from before they were kept)."""
    try:
        stored = json.loads(get_setting_raw(conn, _base_key(instance_id)) or "null")
    except (TypeError, ValueError):
        return None
    if isinstance(stored, list):   # only the names
        return {p: None for p in stored if isinstance(p, str)} if key == "ficheros" else None
    files = stored.get(key) if isinstance(stored, dict) else None
    if not isinstance(files, dict):
        return None
    return {p: (i if isinstance(i, list) else None) for p, i in files.items() if isinstance(p, str)}


def root_identity(url: str) -> Optional[list]:
    """`_device` of a folder given by its instance url; None when it can't be read."""
    from .library.carpeta import ruta_de_carpeta
    try:
        return _device(ruta_de_carpeta(url))
    except (ValueError, IntegrationError):
        return None


def _device(root: str) -> Optional[list]:
    """[device, inode] of the folder's root: a mount on it, even a bind mount of the same filesystem, changes it."""
    try:
        st = os.stat(root)
    except OSError:
        return None
    return [int(st.st_dev), int(st.st_ino)]


def _share_changed(conn: sqlite3.Connection, instance, rules: dict) -> None:
    """The folder's root is another one than at its baseline: a share was mounted there after it (or mounted again).
    Its files can't be told apart from new ones by the list, so the baseline is taken again by when each entry appeared:
    what was already on the share counts as there, and what appeared since the folder was last seen is announced but
    never uploaded alone (`.por_fecha`)."""
    with _RULES:
        if not _still_stands(conn, instance.id, rules):
            return
        since = _SEEN_AT.get(instance.id) or rules.get("activada") or time.time()
        _OBSERVED.pop(instance.id, None)
        # Only what this spell hasn't judged yet goes by date: a remount (a NAS reboot can renumber a btrfs, ZFS or
        # FUSE device) never brings back, or forgets, what was announced or queued.
        # Nor what was there at the last baseline and hasn't been back since (`_absent`).
        base: dict = {"desde": since, "conservar": True}
        if known := _absent(conn, instance.id):
            base["retenidos"] = known
        set_setting(conn, _base_key(instance.id), json.dumps(base))
        current = get_rules(conn, instance.id)
        set_setting(conn, _key(instance.id), json.dumps(
            {**current, "base_pendiente": True, "generacion": current["generacion"] + 1, "dispositivo": None},
            sort_keys=True))
        conn.commit()
    logger.info("Carpeta de entrada «%s»: la carpeta es otra (un recurso montado); se vuelve a tomar "
                "lo que ya había", instance.name)


def _base_keeps_marks(conn: sqlite3.Connection, instance_id: int) -> bool:
    try:
        stored = json.loads(get_setting_raw(conn, _base_key(instance_id)) or "null")
    except (TypeError, ValueError):
        return False
    return isinstance(stored, dict) and stored.get("conservar") is True


def _base_device(conn: sqlite3.Connection, instance_id: int) -> tuple[bool, Optional[list]]:
    """(whether `_store_base` kept the root's identity with its list, that identity or None when it couldn't be read).
    An older list kept none: (False, None)."""
    try:
        stored = json.loads(get_setting_raw(conn, _base_key(instance_id)) or "null")
    except (TypeError, ValueError):
        return False, None
    if not isinstance(stored, dict) or "dispositivo" not in stored:
        return False, None
    device = stored["dispositivo"]
    return True, (device if isinstance(device, list) and len(device) == 2 else None)


def _base_since(conn: sqlite3.Connection, instance_id: int) -> Optional[float]:
    try:
        stored = json.loads(get_setting_raw(conn, _base_key(instance_id)) or "null")
    except (TypeError, ValueError):
        return None
    since = stored.get("desde") if isinstance(stored, dict) else None
    return float(since) if isinstance(since, (int, float)) and not isinstance(since, bool) else None


def forget_rules(conn: sqlite3.Connection, instance_id: int) -> None:
    """The instance is being deleted. Does NOT commit."""
    with _RULES:
        delete_setting(conn, _key(instance_id))
        delete_setting(conn, _base_key(instance_id))
        delete_setting(conn, _absent_key(instance_id))
        delete_setting(conn, _by_date_key(instance_id))
        delete_setting(conn, _jobs_key(instance_id))
        delete_setting(conn, _batches_key(instance_id))
        _OBSERVED.pop(int(instance_id), None)
        _SEEN_AT.pop(int(instance_id), None)


def _raw(row) -> dict:
    try:
        raw = json.loads(row["raw_json"] or "{}")
    except (TypeError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _signature(row) -> str:
    """What the last scan read of the file: its size and modification time."""
    return f"{row['size_bytes']}:{_raw(row).get('mtime_ns')}"


def _files(conn: sqlite3.Connection, instance_id: int) -> list[dict]:
    from ..models import LocalStatus
    return [dict(r) for r in conn.execute(
        "SELECT id, instance_id, item_type, parent_id, title, path, prepared_path, size_bytes, tmdb_id, poster_url, raw_json "
        "FROM library_items "
        "WHERE instance_id = ? AND item_type IN ('movie', 'episode') AND local_status = ? AND path IS NOT NULL",
        (instance_id, LocalStatus.AVAILABLE.value),
    ).fetchall()]


def _held(conn: sqlite3.Connection, instance_id: int, every: bool = False) -> dict[str, Optional[list]]:
    """The videos the library keeps but its last scan couldn't see (Faltante): path -> their file's `_identity`, as
    that library row has it (None: not known). With `every`, all the folder's videos."""
    from ..models import LocalStatus
    held = {}
    for row in conn.execute(
            "SELECT path, size_bytes, raw_json FROM library_items WHERE instance_id = ? AND item_type IN "
            "('movie', 'episode') AND (? OR local_status = ?) AND path IS NOT NULL",
            (instance_id, every, LocalStatus.MISSING.value)):
        raw = _raw(row)
        held[row["path"]] = ([raw["file_id"][1], row["size_bytes"], raw["mtime_ns"]]
                             if raw.get("file_id") and raw.get("mtime_ns") else None)
    return held


def _mark_existing(conn: sqlite3.Connection, instance_id: int, present: Optional[set[str]], *,
                   keep_marked: bool = False) -> None:
    # Every file that was there when it was turned on (all of them when that list is missing), whatever an earlier
    # spell as an intake folder left on it: it is not new. One that arrived since keeps going as new.
    # `keep_marked` (the same spell, on a share mounted again): a file this spell already judged keeps its mark.
    for row in _files(conn, instance_id):
        if keep_marked and _raw(row).get("entrada"):
            continue
        if present is not None and row["path"] not in present:
            _write_mark(conn, row["id"], None, commit=False)   # what an earlier spell left on it doesn't count
            continue
        mark = {"estado": PREVIOUS, "firma": _signature(row)}
        earlier = _raw(row).get("entrada") or {}
        if batch := _attempt_batch(earlier):
            mark["lote"] = batch   # a job «Subir sola» queued earlier is still its own: a move cancels it
            if isinstance(earlier.get("trabajos"), list):
                mark["trabajos"] = earlier["trabajos"]
        _write_mark(conn, row["id"], mark, commit=False)


def _write_mark(conn: sqlite3.Connection, item_id: int, mark: Optional[dict], *, commit: bool = True) -> None:
    row = conn.execute("SELECT raw_json FROM library_items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        return
    raw = {**_raw(row), "entrada": mark}
    conn.execute("UPDATE library_items SET raw_json = ? WHERE id = ?", (json.dumps(raw, ensure_ascii=False), item_id))
    if commit:
        conn.commit()


def _look(raiz: str) -> dict[str, tuple[int, int]]:
    from .library.carpeta import _videos
    found = {}
    for path in _videos(raiz):
        try:
            st = os.stat(path)
        except OSError:
            continue
        found[path] = (int(st.st_size), st.st_mtime_ns)
    return found


def _identified_by(conn: sqlite3.Connection, row: dict) -> Optional[str]:
    """How the film, or the episode's series, was identified (carpeta.identificar's «identificacion»). A film whose file
    isn't the one that got the record (another put at the same path since) is "otro_fichero"; an episode whose own name
    carries an id of another title than its series', "otro_titulo": neither goes up alone."""
    from .library.carpeta import huella_de_fichero, otro_fichero
    if row["item_type"] == "movie":
        raw = _raw(row)
        how = raw.get("identificacion")
        if how in ("id", "usuario") and otro_fichero(raw.get("fichero_identificado"), huella_de_fichero(row["path"])):
            return "otro_fichero"
        return how
    series = conn.execute(
        "SELECT s.raw_json, s.tmdb_id, s.imdb_id, s.tvdb_id, s.path FROM library_items e JOIN library_items s "
        "ON s.id = e.parent_id WHERE e.id = ?", (row["parent_id"],)).fetchone()
    if not series:
        return None
    how = _raw(series).get("identificacion")
    if how in ("id", "usuario") and _names_other_title(conn, row, series, how):
        return "otro_titulo"
    return how


def _names_other_title(conn: sqlite3.Connection, row: dict, series, how: str) -> bool:
    """Whether the episode's folders and file name below the intake folder carry an id its series doesn't have, or one
    it can't be checked against. A series the user confirmed skips the folders its episodes shared then (the series'
    path when confirmed, or what the file shares with it): they chose that record knowing those, whose ids they may have
    overruled. A season folder that came later, and the file's own name, still count."""
    from .library.carpeta import _todos_los_ids
    instance_id = row.get("instance_id")
    if instance_id is None:
        found = conn.execute("SELECT instance_id FROM library_items WHERE id = ?", (row["id"],)).fetchone()
        instance_id = found["instance_id"] if found else None
    root = _root(conn, instance_id) if instance_id is not None else None
    try:
        parts = os.path.relpath(row["path"], root).split(os.sep) if root else [os.path.basename(row["path"])]
    except ValueError:
        parts = [os.path.basename(row["path"])]
    # A record confirmed before that folder was kept skips none (the series' current path may be a new season's).
    confirmed = _raw(series).get("carpeta_confirmada") if how == "usuario" else None
    if confirmed:
        try:
            below = os.path.relpath(row["path"], os.path.commonpath([row["path"], confirmed])).split(os.sep)
        except ValueError:
            below = []
        if 0 < len(below) <= len(parts):
            parts = below
    own = {"tmdb": series["tmdb_id"], "imdb": series["imdb_id"], "tvdb": series["tvdb_id"]}
    # One its series has with another value, or of a source the series has none of (it can't be checked): not alone.
    return any(not own.get(source) or str(own[source]).lower() != value
               for source, value in _todos_los_ids(os.sep.join(parts)))


def _poster(conn: sqlite3.Connection, row: dict) -> Optional[str]:
    if row.get("poster_url") or row["item_type"] == "movie":
        return row.get("poster_url")
    series = conn.execute(
        "SELECT s.poster_url FROM library_items e JOIN library_items s ON s.id = e.parent_id WHERE e.id = ?",
        (row["parent_id"],)).fetchone()
    return series["poster_url"] if series else None


def _green(checks: dict) -> bool:
    """Every check passed, with no skipped (yellow) one but the informative ones, and no warning."""
    return bool(checks.get("ready")) and not checks.get("avisos") and all(
        c.get("status") == "ok" or (c.get("status") == "skip" and c.get("id") in _INFORMATIVE_SKIPS)
        for c in checks.get("checks") or [])


def _environment_reason(checks: dict) -> str:
    """Why the environment check stopped it. An uploads folder qBittorrent doesn't see stops it too, though it only warns
    in the wizard: nobody is there to see that the torrent wouldn't seed."""
    unseen = i18n.t("qBittorrent no ve la carpeta de subidas")
    if any(c.get("label") == unseen for c in checks.get("checks") or []):
        return unseen
    return i18n.t("falla una comprobación del entorno (qBittorrent, hosts de imágenes o el tracker)")


def _identification_owed(conn: sqlite3.Connection, row: dict) -> bool:
    """Whether the file's film or series still waits for its TMDb search (with a key to do it): judged now it would be
    «sin identificar» only because its turn hasn't come."""
    from .tmdb_titles import tmdb_configured
    if row["tmdb_id"] or not tmdb_configured(conn):
        return False
    if row["item_type"] == "movie":
        title = row
    else:
        title = conn.execute("SELECT s.tmdb_id, s.raw_json FROM library_items e JOIN library_items s "
                             "ON s.id = e.parent_id WHERE e.id = ?", (row["parent_id"],)).fetchone()
    return bool(title) and not title["tmdb_id"] and "candidatos" not in _raw(title)


def evaluate(conn: sqlite3.Connection, row: dict, rules: dict) -> dict:
    """What can be done with a new file: per target tracker «listo», «bloqueado» (with why) or «ya_lo_tiene»."""
    from .batches import _first_failure
    from .emu_catalog import get_item_comparison, motivo_ya_lo_tiene
    from .upload_checks import run_upload_checks

    if not row.get("tmdb_id"):
        return {"estado": UNIDENTIFIED}
    tag = rules.get("tag") or None
    per: dict[str, dict] = {}
    green: dict[str, dict] = {}
    for tracker_id in rules["trackers"]:
        reason = trackers.motivo_para_no_subir(conn, tracker_id)
        if reason:
            per[tracker_id] = {"estado": BLOCKED, "motivo": reason}
            continue
        checks = run_upload_checks(conn, row["id"], scope="content", tracker=tracker_id,
                                   ajustes={"tag": tag} if tag else None)
        if not checks.get("ready"):
            per[tracker_id] = {"estado": BLOCKED, "motivo": _first_failure(checks)}
            continue
        tracker = trackers.obtener(tracker_id)
        comparison = get_item_comparison(conn, row["id"], tracker=tracker)
        conclusion = comparison.get("conclusion") or {}
        if conclusion.get("ya_lo_tiene"):
            per[tracker_id] = {"estado": "ya_lo_tiene", "motivo": motivo_ya_lo_tiene(tracker)}
            continue
        per[tracker_id] = {"estado": READY}
        # Only a tracker whose catalog was read and has nothing of it can take it unattended: a trump, a mixed or a
        # comparison that couldn't be made («sin-comparar») is for a person to judge.
        if _green(checks) and comparison.get("available", True) is not False and not conclusion:
            green[tracker_id] = checks
    state = READY if any(p["estado"] == READY for p in per.values()) else BLOCKED
    return {"estado": state, "trackers": per, "_green": green}


class RulesChanged(Exception):
    """The folder's rules were saved, or it moved or was switched off, while a file was being checked."""


def _catalog_clear(conn: sqlite3.Connection, item_id: int, tracker_id: str) -> bool:
    from .emu_catalog import get_item_comparison
    comparison = get_item_comparison(conn, item_id, tracker=trackers.obtener(tracker_id))
    return comparison.get("available", True) is not False and not comparison.get("conclusion")


def _note_queuing(conn: sqlite3.Connection, row: dict, targets: list[str], instance_id: int) -> str:
    """Before queuing: the mark says to which trackers and with which batch id, so a check cut right before or after
    the queue took it can tell which happened from the queue itself (`_settle`): only this attempt's jobs carry it.
    The folder keeps the batch id too, for a move or a deletion. The caller holds the library and rules locks. Returns
    the batch id."""
    from .batches import new_batch_id
    current = conn.execute("SELECT raw_json FROM library_items WHERE id = ?", (row["id"],)).fetchone()
    mark = (_raw(current).get("entrada") or {}) if current else {}
    batch_id = new_batch_id()
    mark = {k: v for k, v in mark.items() if k != "trabajos"}   # an earlier attempt's: never this one's
    # Earlier attempts' stay while any of their jobs still waits.
    kept = [b for b in _stored_batches(conn, instance_id) if conn.execute(
        "SELECT 1 FROM upload_jobs WHERE lote_id = ? AND status = 'queued' LIMIT 1", (b,)).fetchone()]
    set_setting(conn, _batches_key(instance_id), json.dumps([*kept, batch_id]))
    _write_mark(conn, row["id"], {**mark, "encolando": targets, "encolando_lote": batch_id})   # commits both
    return batch_id


def _store_jobs(conn: sqlite3.Connection, instance_id: int, own: list[int]) -> None:
    """Also by folder, so a move still finds them once the file's row is gone; only those still waiting stay. Does NOT
    commit."""
    kept = _stored_jobs(conn, instance_id)
    if kept:
        kept = [r["id"] for r in conn.execute(
            f"SELECT id FROM upload_jobs WHERE status = 'queued' AND id IN ({','.join('?' * len(kept))})",
            kept).fetchall()]
    if set(own) - set(kept):
        set_setting(conn, _jobs_key(instance_id), json.dumps(sorted(set(kept) | set(own))))


def _restore_stored_jobs(conn: sqlite3.Connection, row: dict, own: list[int]) -> None:
    """`_settle`'s part of `_store_jobs`, for an attempt whose ids couldn't be stored right after the queue took them:
    those still waiting, while its folder is still an intake folder (a move or a deletion already cancelled the rest)."""
    try:
        instance_id = row.get("instance_id")
        if instance_id is None:
            found = conn.execute("SELECT instance_id FROM library_items WHERE id = ?", (row["id"],)).fetchone()
            instance_id = found["instance_id"] if found else None
        if instance_id is None or not own:
            return
        with _RULES:
            if get_setting_raw(conn, _key(instance_id)) is None:
                return
            waiting = [r["id"] for r in conn.execute(
                f"SELECT id FROM upload_jobs WHERE status = 'queued' AND id IN ({','.join('?' * len(own))})",
                own).fetchall()]
            if waiting and set(waiting) - set(_stored_jobs(conn, instance_id)):
                _store_jobs(conn, instance_id, waiting)
                conn.commit()
    except sqlite3.Error:
        logger.exception("Carpeta de entrada: no se pudieron apuntar los trabajos de «%s»", row.get("title"))


def _note_jobs(conn: sqlite3.Connection, row: dict, batch_id: str, instance_id: Optional[int]) -> None:
    """Right after the queue took them, still under the locks a move takes: the attempt's job ids go into the mark
    («trabajos»), so a move before the check settles it cancels exactly those, and a retry the user makes later never
    counts as one. A failed write leaves it to `_settle`, which tells them apart by batch."""
    try:
        current = conn.execute("SELECT raw_json FROM library_items WHERE id = ?", (row["id"],)).fetchone()
        mark = (_raw(current).get("entrada") or {}) if current else {}
        if mark.get("encolando_lote") != batch_id:
            return
        own = [r["id"] for r in conn.execute(
            f"SELECT id FROM upload_jobs WHERE library_item_id = ? AND {_OWN_IN_BATCH} ORDER BY id",
            (row["id"], batch_id, batch_id)).fetchall()]
        if own and instance_id is not None:
            _store_jobs(conn, instance_id, own)
        if own:
            _write_mark(conn, row["id"], {**mark, "trabajos": own})
    except sqlite3.Error:
        logger.exception("Carpeta de entrada: no se pudieron apuntar los trabajos de «%s»", row["title"])


def _queued_by_attempt(conn: sqlite3.Connection, row: dict) -> Optional[dict]:
    """The last queuing attempt as the queue saw it (`_settle`: «encolado» and «lote» when it took any). None when the
    queue can't be read: the mark keeps its batch id and the next check settles it."""
    try:
        current = conn.execute("SELECT raw_json FROM library_items WHERE id = ?", (row["id"],)).fetchone()
        mark = (_raw(current).get("entrada") or {}) if current else {}
        return _settle(conn, row, mark) if mark.get("encolando") else {}
    except sqlite3.Error:
        logger.exception("Carpeta de entrada: no se pudo leer la cola para «%s»", row["title"])
        return None


def _written_before(row: dict, rules: dict) -> bool:
    """Whether the file was last written before the folder became an intake folder (whole seconds: one written in that
    same second is not). Unknown time: not."""
    mtime = _raw(row).get("mtime")
    activated = rules.get("activada") or 0
    return isinstance(mtime, (int, float)) and bool(activated) and mtime < int(activated)


def _in_folder_before(path: str, rules: dict) -> bool:
    """Whether the file's entry (the link itself) dates from before the folder became an intake folder (its ctime).
    Unreadable: as if it did, so it isn't uploaded alone."""
    activated = rules.get("activada") or 0
    if not activated:
        return False
    try:
        return os.lstat(path).st_ctime < int(activated)
    except OSError:
        return True


def _sent_to(conn: sqlite3.Connection, item_id: int, tracker: str) -> bool:
    """Whether this file already went to that tracker: a completed upload, one whose result is uncertain (its POST
    started), one whose torrent reached the tracker before it failed or was cancelled, or one still running."""
    from .upload_queue import trabajo_activo
    if trabajo_activo(conn, item_id, tracker):
        return True
    return conn.execute(
        "SELECT 1 FROM upload_jobs WHERE library_item_id = ? AND tracker = ?"
        " AND (status = 'completed' OR post_iniciado_at IS NOT NULL OR torrent_subido = 1) LIMIT 1", (item_id, tracker)).fetchone() is not None


def _settle(conn: sqlite3.Connection, row: dict, mark: dict) -> dict:
    """A mark left while its file was being queued: queued or not, as the queue says. A job of the attempt counts as
    queued unless it failed without ever starting (its thread couldn't be started: the queue never took it)."""
    if not mark.get("encolando"):
        return mark
    settled = {k: v for k, v in mark.items() if k not in ("encolando", "encolando_lote", "encolando_desde")}
    batch = _attempt_batch(mark)
    jobs = [(r["id"], r["tracker"]) for r in conn.execute(
        f"SELECT id, tracker FROM upload_jobs WHERE library_item_id = ? AND {_OWN_IN_BATCH}"
        " AND (status != 'failed' OR started_at IS NOT NULL)", (row["id"], batch, batch)).fetchall()] if batch else []
    queued = [t for t in mark["encolando"] if t in {tracker for _, tracker in jobs}]
    if queued:
        # «trabajos»: the jobs this attempt created, the provenance a move or a deletion cancels by. Those stored right
        # after the queue took them, when there are; else its batch's that aren't the user's retries.
        taken = sorted(job_id for job_id, tracker in jobs if tracker in queued)
        own = [j for j in _own_jobs(mark) if j in taken] or taken
        settled.update(estado=QUEUED, encolado=queued, lote=batch, trabajos=own)
        _restore_stored_jobs(conn, row, own)
    else:
        settled["sin_subir_solo"] = i18n.t("se cortó antes de encolarlo")
    return settled


def auto_upload(conn: sqlite3.Connection, row: dict, rules: dict, result: dict,
                instance_id: Optional[int] = None, left_out: Optional[dict] = None) -> tuple[list[str], Optional[str]]:
    """Queues the file to the trackers that can take it unattended. (trackers queued, why not, when none). `left_out`
    gets why each tracker it could go to wasn't queued, when others were. RulesChanged when the rules it was checked
    with no longer stand."""
    from .nomenclature import ORIGEN_NOMBRE, detectar_proveedor
    from .source_assistant import build_editable_nomenclature_fields
    from .upload_checks import run_upload_checks

    how = _identified_by(conn, row)
    if how == "otro_fichero":
        return [], i18n.t("el archivo no es el que se identificó (otro ocupa su ruta): confirma su ficha tú")
    if how == "otro_titulo":
        return [], i18n.t("su nombre lleva un id de otro título que el de su serie: confirma su ficha tú")
    if how == "copia":
        return [], i18n.t("tomó la ficha de otra copia con el mismo título y año: confírmala tú")
    if how not in ("id", "usuario"):
        return [], i18n.t("se identificó con una propuesta de TMDb, no por su id: confírmala tú")
    green = result.get("_green") or {}
    if not green:
        return [], i18n.t("tiene avisos en las comprobaciones, falta leer el catálogo del tracker o ya hay algo de este título")
    fields = build_editable_nomenclature_fields(row["id"], conn=conn, tag_override=rules.get("tag") or None)
    if fields.get("blocked") or fields.get("error") or not fields.get("fields"):
        return [], i18n.t("no se pudo preparar el nombre")
    if any(fields.get(k) for k in ("title_warning", "source_warning", "audio_warning", "audio_sin_idioma",
                                   "source_mismatch_warning")):
        return [], i18n.t("el nombre tiene avisos (título, fuente o audio)")
    # The provider only when the file's own name says it: TMDb's (where the film can be watched) is a guess for a person
    # to confirm in the wizard, and nobody reads this name before it is uploaded.
    named, origin = detectar_proveedor(row, fields["fields"].get("source"))
    fields = {**fields, "fields": {**fields["fields"], "provider": named if origin == ORIGEN_NOMBRE else None}}
    # Every tracker it goes to must pass its own environment check (its connection, image hosts, qBittorrent).
    environment = {t: run_upload_checks(conn, row["id"], scope="environment", tracker=t)
                   for t in rules["trackers"] if t in green}
    targets = [t for t, checks in environment.items() if _green(checks)]
    if not targets:
        return [], _environment_reason(next(iter(environment.values()), {}))
    # Why each tracker it could go to is left out while others go: said in its notice, not lost behind those queued.
    left = {} if left_out is None else left_out
    for t, p in (result.get("trackers") or {}).items():
        if p.get("estado") == READY and t not in green:
            left[t] = i18n.t("tiene avisos en las comprobaciones, falta leer el catálogo del tracker o ya hay algo de este título")
        elif p.get("estado") == READY and t not in targets:
            left[t] = _environment_reason(environment.get(t) or {})
    # Right before queuing, and with no save in between: the rules it was checked with still stand, the file is still
    # the one checked, and no tracker's catalog got something of this title meanwhile (the daily read can add it).
    # The catalog's writes wait from that read until the job is in the queue (CATALOG_WRITES). The library lock first,
    # in the same order as everything else that takes it with the rules' (deleting the folder, the check).
    from .emu_catalog import CATALOG_WRITES
    from .library import SyncAlreadyRunning, _sin_sincronizar
    try:
        with _sin_sincronizar(), _RULES, CATALOG_WRITES:
            return _queue_if_still_clear(conn, row, rules, green, fields, targets, instance_id, left)
    except SyncAlreadyRunning:
        return [], i18n.t("Hay una sincronización de biblioteca en marcha")


def _root(conn: sqlite3.Connection, instance_id: int) -> Optional[str]:
    from .instances import get_instance
    from .library.carpeta import ruta_de_carpeta
    instance = get_instance(conn, instance_id)
    return ruta_de_carpeta(instance.url, conn) if instance and instance.type == "carpeta" else None


def _inside_folder(conn: sqlite3.Connection, row: dict, instance_id: int) -> bool:
    """Whether the file, links followed, is in the intake folder itself: what is put there decides what goes up alone,
    not another file a link there points at."""
    from .instances import get_instance
    from .library.carpeta import ruta_de_carpeta
    instance = get_instance(conn, instance_id)
    if instance is None:
        return False
    from .path_mapping import resolve_local_path, ruta_de_lectura
    root = os.path.realpath(ruta_de_carpeta(instance.url, conn))
    # Both the library's path and the one the upload will read (a prepared copy, or a path mapping, can differ).
    read = ruta_de_lectura(row, conn) or row["path"]
    for path in (row["path"], resolve_local_path(read, conn) or read):
        try:
            if os.path.commonpath([root, os.path.realpath(path)]) != root:
                return False
        except ValueError:   # different drives
            return False
    return True


MOUNTINFO = "/proc/self/mountinfo"


def _mount_points() -> Optional[list[str]]:
    """Every mount point the system has (Linux's mount table), so a bind mount of the same disk, which keeps its
    device number, is seen too. None where the table can't be read."""
    try:
        with open(MOUNTINFO, encoding="utf-8", errors="surrogateescape") as fh:
            lines = fh.read().split("\n")   # only LF: splitlines() would also cut a name at U+2028
    except OSError:
        return None
    points = []
    for line in lines:
        fields = line.split(" ")
        if len(fields) > 4:
            # Spaces, tabs, newlines and backslashes come escaped as octal (\040...).
            points.append(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), fields[4]))
    return points


def _on_other_mount(path: str, rules: dict, root: Optional[str] = None) -> Optional[bool]:
    """Whether the file sits on something mounted inside the folder: another device than the folder's root had at its
    baseline, or (with `root`) any mount point between the root and the file, a bind mount of the same disk too. The
    root's identity doesn't see either change (`_share_changed`), so its files can't be told from arrivals and none
    goes up alone. An unreadable file: as if it did. None: the mount table can't be read, so it can't tell (not alone
    either)."""
    device = rules.get("dispositivo")
    try:
        if device and os.stat(path).st_dev != device[0]:
            return True
    except OSError:
        return True
    if root is None:
        return False
    points = _mount_points()
    if points is None:
        return None   # no mount table: a bind mount of the same disk can't be ruled out, so nothing goes up alone
    try:
        root = os.path.realpath(root)
        target = os.path.realpath(path)   # the file itself can be a bind mount, not only a folder above it
        for point in points:
            if point != root and os.path.commonpath([root, point]) == root \
                    and os.path.commonpath([point, target]) == point:
                return True
    except ValueError:
        return True
    return False


def _reads_same_file(conn: sqlite3.Connection, row: dict) -> bool:
    """Whether the upload would read the very file this check watched settle, not a prepared copy or a mapped path."""
    from .path_mapping import resolve_local_path, ruta_de_lectura
    read = ruta_de_lectura(row, conn) or row["path"]
    read = resolve_local_path(read, conn) or read
    try:
        return os.path.samefile(read, row["path"])
    except OSError:
        return False


def _fingerprint(st: os.stat_result) -> list[int]:
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]


def approval_valid(conn, job: dict, *, source: str | None = None, prepared: str | None = None) -> bool:
    """Re-read the folder and library even after the worker took the job. Check the opened file, including
    the exact source chosen by nomenclature. Only the worker's output link can live outside the intake root."""
    from .path_mapping import resolve_local_path, ruta_de_lectura

    saved = job.get("intake_approval")
    if saved == "manual":
        return True
    try:
        from .mkv_remux import modo_pistas
        approval = json.loads(saved)
        if not isinstance(approval, dict) or approval["track_mode"] != modo_pistas(conn):
            return False
        current = conn.execute(
            "SELECT intake_approval, library_item_id, tracker, source_path, prepared_path, remux_snapshot_json "
            "FROM upload_jobs WHERE id = ?",
            (job["id"],)).fetchone()
        if not current or any(current[k] != job[k] for k in ("intake_approval", "library_item_id", "tracker", "source_path")):
            return False
        if prepared is not None and current["prepared_path"] != prepared:
            return False
        item = conn.execute("SELECT * FROM library_items WHERE id = ?", (job["library_item_id"],)).fetchone()
        if not item or item["item_type"] not in ("movie", "episode"):
            return False
        row = dict(item)
        instance_id = row["instance_id"]
        rules = get_rules(conn, instance_id)
        root = _root(conn, instance_id)
        if (not root or rules["base_pendiente"] or rules["auto_upload"] is not True
                or job["tracker"] not in rules["trackers"]
                or not _still_stands(conn, instance_id, {"generacion": approval["generation"]})
                or approval["instance"] != instance_id or approval["item"] != row["id"]
                or approval["path"] != row["path"] or approval["path"] != job["source_path"]
                or approval["root"] != os.path.realpath(root, strict=True)
                or not rules["dispositivo"] or approval["device"] != rules["dispositivo"]
                or _device(root) != approval["device"]):
            return False
        read = ruta_de_lectura(row, conn)
        paths = {row["path"], resolve_local_path(read, conn) or read}
        if source is not None:
            paths.add(source)
        for path in paths:
            real = os.path.realpath(path, strict=True)
            if (real != approval["real"] or os.path.commonpath([approval["root"], real]) != approval["root"]
                    or _on_other_mount(path, rules, root) is not False):
                return False
        expected = {path: approval["file"] for path in paths}
        if prepared is not None:
            from .upload_folder import in_uploads_folder
            snapshot = json.loads(current["remux_snapshot_json"])
            if (not isinstance(snapshot, dict) or snapshot["intake_source"] != approval["file"]
                    or snapshot["intake_mode"] != approval["track_mode"]):
                return False
            if not in_uploads_folder(prepared):
                return False
            if os.path.islink(prepared) and os.path.realpath(prepared, strict=True) != approval["real"]:
                return False
            copy = snapshot["intake_copy"]
            if copy is not None and (prepared in paths or os.path.islink(prepared) or copy[:2] == approval["file"][:2]):
                return False
            expected[prepared] = approval["file"] if copy is None else copy
        for path, identity in expected.items():
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            try:
                st = os.fstat(fd)
                if (not stat.S_ISREG(st.st_mode) or _fingerprint(st) != identity
                        or not os.path.samestat(st, os.stat(path))):
                    return False
            finally:
                os.close(fd)
        return True
    except (OSError, ValueError, TypeError, KeyError, IntegrationError, RecursionError):
        return False


def edit_error() -> str:
    return i18n.t("Subir sola no pudo preparar una copia independiente para editar las pistas o el título. Revisa los ajustes de reflink o súbelo tú.")


def approval_error() -> str:
    return i18n.t("No se pudo verificar el archivo aprobado en la carpeta de entrada. Revisa el archivo y súbelo tú.")


def _queue_if_still_clear(conn: sqlite3.Connection, row: dict, rules: dict, green: dict, fields: dict,
                          targets: list[str], instance_id: Optional[int],
                          left: Optional[dict] = None) -> tuple[list[str], Optional[str]]:
    """auto_upload's last step, under the library, rules and catalog locks. `left`: why a tracker wasn't queued."""
    left = {} if left is None else left
    from .batches import BatchRejected, enqueue_batch
    if instance_id is not None and not _still_stands(conn, instance_id, rules):
        raise RulesChanged()
    if instance_id is not None and not _inside_folder(conn, row, instance_id):
        return [], i18n.t("es un enlace a un archivo de fuera de la carpeta de entrada: súbelo tú")
    try:
        st = os.stat(row["path"])
        unchanged = (stat.S_ISREG(st.st_mode) and f"{st.st_size}:{st.st_mtime_ns}" == _signature(row)
                     and _raw(row).get("file_id") == [st.st_dev, st.st_ino])
    except OSError:
        unchanged = False
    if not unchanged:
        return [], i18n.t("el archivo cambió mientras se comprobaba")
    root = _root(conn, instance_id) if instance_id is not None else None
    if root is not None and rules.get("dispositivo") and _device(root) != list(rules["dispositivo"]):
        # Another share (or a bind mount) over the folder since its baseline: the next check handles the change.
        return [], i18n.t("la carpeta de entrada cambió de recurso mientras se comprobaba: súbelo tú")
    mounted = _on_other_mount(row["path"], rules, root)
    if mounted is None:
        return [], i18n.t("no se pudo leer la tabla de montajes para descartar un disco montado dentro: súbelo tú")
    if mounted:
        return [], i18n.t("está en otro disco montado dentro de la carpeta de entrada: súbelo tú")
    if not _reads_same_file(conn, row):
        return [], i18n.t("la subida leería otro archivo (una copia preparada o una ruta asignada): súbelo tú")
    targets = [t for t in targets if not _sent_to(conn, row["id"], t)]
    if not targets:
        return [], i18n.t("ya se subió (o se está subiendo) a ese tracker")
    clear = [t for t in targets if _catalog_clear(conn, row["id"], t)]
    if not clear:
        return [], i18n.t("el catálogo del tracker tiene algo de este título desde que se comprobó")
    for t in targets:
        if t not in clear:
            left[t] = i18n.t("el catálogo del tracker tiene algo de este título desde que se comprobó")
    targets = clear
    main = trackers.principal(conn).id
    targets = sorted(targets, key=lambda t: t != main)
    first = targets[0]  # its checks are the ones the batch carries
    if not rules.get("dispositivo"):
        return [], i18n.t("la carpeta de entrada necesita volver a tomar su lista inicial: súbelo tú")
    if not root or not (device := _device(root)) or device != rules["dispositivo"]:
        return [], i18n.t("la carpeta de entrada cambió de recurso mientras se comprobaba: súbelo tú")
    from .mkv_remux import modo_pistas
    approval = json.dumps({
        "track_mode": modo_pistas(conn),
        "instance": instance_id, "item": row["id"], "generation": rules["generacion"],
        "root": os.path.realpath(root), "device": device, "path": row["path"],
        "real": os.path.realpath(row["path"]), "file": _fingerprint(st),
    })
    batch_id = _note_queuing(conn, row, targets, instance_id)
    try:
        # Unticked «Anónima» leaves it to the group's own marks in each tracker, like the wizard does.
        queued = enqueue_batch(conn, [{"item_id": row["id"], "checks": green[first], "campos": fields["fields"]}],
                               targets, maximum=1, anonymous=True if rules.get("anonymous") else None,
                               batch_id=batch_id, intake_approval=approval)
    except BatchRejected as exc:
        return [], "; ".join(exc.reasons)
    if batch_id is not None:
        _note_jobs(conn, row, batch_id, instance_id)
    done = [r["tracker"] for r in queued["resultados"] if r["status"] == "queued"]
    errors = [e for r in queued["resultados"] if r["status"] != "queued" for e in r.get("errors") or []]
    for r in queued["resultados"]:
        if r["status"] != "queued":
            left[r["tracker"]] = (r.get("errors") or [i18n.t("No se pudo encolar.")])[0]
    if done:
        return done, None
    return [], errors[0] if errors else i18n.t("No se pudo encolar.")


def _names(ids) -> str:
    return ", ".join(trackers.obtener(t).nombre for t in ids)


REASONS_SHOWN = 3   # why files couldn't be uploaded alone, in a grouped notice


def _notices(conn: sqlite3.Connection, folder: str, done: list[tuple[dict, dict]],
             live: Optional[dict] = None) -> list[tuple[list, str, str, dict]]:
    """What to announce for the marked files: (rows it covers, title, body, emit's other arguments). `live`: each queued
    file's `_live_trackers`, read once by the caller so its count says the same as the notice."""
    live = {} if live is None else live
    for row, m in done:
        if m["estado"] == QUEUED and row["id"] not in live:
            live[row["id"]] = _live_trackers(conn, row["id"], m)
    if len(done) > NOTICES_PER_FOLDER:
        ready = sum(1 for _, m in done if m["estado"] == READY)
        # Not one whose every job was cancelled or failed since (can't tell which were its own: it counts).
        queued = sum(1 for row, m in done if m["estado"] == QUEUED and live[row["id"]] != set())
        body = i18n.t("{listos} listos para subir y {encolados} encolados solos; el resto, por revisar.", listos=ready,
                      encolados=queued)
        why = [m["sin_subir_solo"] for _, m in done if m["estado"] == READY and m.get("sin_subir_solo")]
        if why:
            reasons = list(dict.fromkeys(why))   # the most common first, at most REASONS_SHOWN of them
            reasons.sort(key=why.count, reverse=True)
            listed = "; ".join(reasons[:REASONS_SHOWN]) + (f" (+{len(reasons) - REASONS_SHOWN})" if len(reasons) > REASONS_SHOWN else "")
            body += " " + i18n.t("{n} no se han podido subir solos: {motivos}.", n=len(why), motivos=listed)
        return [([row for row, _ in done], i18n.t("{n} nuevos en «{carpeta}»", n=len(done), carpeta=folder), body,
                 {"link": "/library", "level": "info" if ready or queued else "warning"})]
    notices = []
    for row, mark in done:
        common = {"content_title": row["title"], "poster_url": _poster(conn, row)}
        state = mark["estado"]
        per = mark.get("trackers") or {}
        if state == QUEUED and (still := _still_queued(conn, row["id"], mark, live[row["id"]])):
            body = i18n.t("Nuevo en «{carpeta}»: se ha encolado solo para {trackers} (beta).", carpeta=folder,
                          trackers=_names(still))
            # Every other target, with its own reason: blocked when checked, or left out when queuing.
            not_queued = mark.get("no_encolados") or {}
            by_reason: dict[str, list[str]] = {}
            for t, p in per.items():
                if t in (mark.get("encolado") or []):
                    continue
                reason = not_queued.get(t) if p["estado"] == READY else p.get("motivo")
                if reason:
                    by_reason.setdefault(reason, []).append(t)
            for reason, ids in by_reason.items():
                body += " " + i18n.t("No se ha subido solo a {trackers}: {motivo}.", trackers=_names(ids),
                                     motivo=reason)
            notices.append(([row], i18n.t("Subida encolada"), body, {"link": "/uploads", **common}))
        elif state == QUEUED:
            # Every job it queued was cancelled or failed before this notice: said so, not «queued».
            body = i18n.t("Nuevo en «{carpeta}»: se encoló solo, pero esa subida ya no sigue en cola (se canceló o "
                          "falló).", carpeta=folder)
            notices.append(([row], i18n.t("Ya no está en cola"), body,
                            {"link": "/uploads", "level": "warning", **common}))
        elif state == READY:
            body = i18n.t("Nuevo en «{carpeta}»: se puede subir a {trackers}.", carpeta=folder,
                          trackers=_names(t for t, p in per.items() if p["estado"] == READY))
            if mark.get("sin_subir_solo"):
                body += " " + i18n.t("No se ha subido solo: {motivo}.", motivo=mark["sin_subir_solo"])
            notices.append(([row], i18n.t("Listo para subir"), body, {"link": f"/subir/{row['id']}", **common}))
        elif state == UNIDENTIFIED:
            notices.append(([row], i18n.t("Falta identificarlo"),
                            i18n.t("Nuevo en «{carpeta}»: confirma su ficha de TMDb en Biblioteca para poder subirlo.",
                                   carpeta=folder), {"link": "/library", "level": "warning", **common}))
        else:
            reason = next((p["motivo"] for p in per.values() if p.get("motivo")), "")
            notices.append(([row], i18n.t("No se puede subir"),
                            i18n.t("Nuevo en «{carpeta}»: {motivo}", carpeta=folder, motivo=reason),
                            {"link": f"/subir/{row['id']}", "level": "warning", **common}))
    return notices


def _notify(conn: sqlite3.Connection, folder: str, done: list[tuple[dict, dict]],
            instance_id: Optional[int] = None, in_queue: Optional[set] = None) -> list[tuple[dict, dict]]:
    """Each notice is stored in the same commit that clears its files' «aviso_pendiente», so a notice that fails later in
    the batch never brings back one already given; Discord/Telegram get it only after that commit, and after the library
    lock is let go. Under that lock, only files still there and still waiting for this notice are announced (the folder
    may have been deleted meanwhile). While a library sync holds the rows the notices wait, flags and all, for the next
    check: given now, the flags would make them repeat. Returns the files announced; `in_queue` gets those it announced
    as still queued (the task's count says the same)."""
    from .library import SyncAlreadyRunning, _sin_sincronizar
    from .notification_center import emit, forward
    marks = {row["id"]: mark for row, mark in done}
    given: list[tuple[dict, dict]] = []
    sent: list[tuple[str, str, bool, dict]] = []
    try:
        # The rules' lock too (library, then rules, then SQLite): a move or a save can't slip between the generation
        # read here and the notice's commit.
        with _sin_sincronizar(), _RULES:
            generation = get_rules(conn, instance_id)["generacion"] if instance_id is not None else None
            waiting = [(row, mark) for row, mark in done if _still_pending(conn, row["id"], mark, generation)]
            live: dict = {}
            for rows, title, body, extra in _notices(conn, folder, waiting, live):
                try:
                    stored = emit(conn, "intake_ready", title, body, dispatch=False, commit=False, announce=False,
                                  **extra)
                    _clear_pending(conn, rows, marks, generation)
                    conn.commit()
                except BaseException:
                    conn.rollback()
                    raise
                given += [(row, marks[row["id"]]) for row in rows]
                if in_queue is not None:
                    in_queue.update(row["id"] for row in rows
                                    if marks[row["id"]]["estado"] == QUEUED and live.get(row["id"]) != set())
                sent.append((title, body, bool(stored), extra))
    except SyncAlreadyRunning:
        pass
    finally:
        for title, body, stored, extra in sent:   # what was committed is forwarded, even if a later notice failed
            forward(conn, "intake_ready", title, body, stored=stored, **extra)
    return given


def _still_pending(conn: sqlite3.Connection, item_id: int, mark: dict, generation: Optional[int] = None) -> bool:
    """Still waiting for this notice. Judged by rules that changed since (a save, or the folder moved) and not queued:
    not announced (the next check judges it again); what was queued is announced, unless every job it queued was
    cancelled since (a move cancels what hadn't started)."""
    current = conn.execute("SELECT raw_json FROM library_items WHERE id = ?", (item_id,)).fetchone()
    stored = (_raw(current).get("entrada") or {}) if current else {}
    if generation is not None and stored.get("generacion") != generation:
        if not mark.get("encolado"):
            return False
        # Queued, then the folder moved and that move cancelled what hadn't started: nothing left to announce. Only
        # this attempt's own jobs (its batch id): a later one the user queued doesn't make it true.
        if not _live_trackers(conn, item_id, mark):
            return False
    return bool(stored.get("aviso_pendiente")) and stored.get("firma") == mark.get("firma")


def _live_trackers(conn: sqlite3.Connection, item_id: int, mark: dict) -> Optional[set[str]]:
    """The trackers whose job of this attempt wasn't cancelled or failed since (a move cancels what hadn't started).
    Its own jobs: «trabajos», else its batch's that aren't the user's retries. None when the mark names neither."""
    own = _own_jobs(mark)
    if own:
        sql, params = f"id IN ({','.join('?' * len(own))})", own
    elif batch := _attempt_batch(mark):
        sql, params = _OWN_IN_BATCH, [batch, batch]
    else:
        return None
    return {r["tracker"] for r in conn.execute(
        f"SELECT tracker FROM upload_jobs WHERE library_item_id = ? AND {sql} AND status NOT IN ('cancelled', 'failed')",
        (item_id, *params)).fetchall()}


def _still_queued(conn: sqlite3.Connection, item_id: int, mark: dict, live=False) -> list[str]:
    """The trackers the notice can still name as queued: those whose job is still alive. Empty when none is; all of
    them only when the mark can't tell which jobs were its own."""
    live = _live_trackers(conn, item_id, mark) if live is False else live
    return list(mark["encolado"]) if live is None else [t for t in mark["encolado"] if t in live]


def _clear_pending(conn: sqlite3.Connection, rows: list, marks: dict, generation: Optional[int] = None) -> None:
    """These files' notice is being stored: they no longer wait for one. Does NOT commit."""
    for row in rows:
        if _still_pending(conn, row["id"], marks[row["id"]], generation):
            # What the notice said, so a queue result a sync kept from being written is kept now.
            _write_mark(conn, row["id"], {k: v for k, v in marks[row["id"]].items() if k != "aviso_pendiente"},
                        commit=False)


def _check_folder(conn: sqlite3.Connection, instance, rules: dict) -> dict:
    """One intake folder: {"nuevos", "listos", "encolados"}. Raises SyncAlreadyRunning when a library sync holds the
    folder (the next check tries again)."""
    from .library import SyncAlreadyRunning, _sin_sincronizar
    from .library.carpeta import disc_folder_root, identificar_pendientes, ruta_de_carpeta

    counts = {"nuevos": 0, "listos": 0, "encolados": 0}
    if rules.get("base_pendiente"):
        _take_baseline(conn, instance, rules)   # SyncAlreadyRunning: the next check takes it
        _OBSERVED[instance.id] = _look(ruta_de_carpeta(instance.url, conn))
        return counts
    device = _device(ruta_de_carpeta(instance.url, conn))
    saved_device = rules.get("dispositivo")
    if device is not None and ((saved_device is None and rules["auto_upload"])
                               or (saved_device is not None and device != saved_device)):
        _share_changed(conn, instance, rules)
        return counts
    if device is not None:
        _SEEN_AT[instance.id] = time.time()
    seen = _look(ruta_de_carpeta(instance.url, conn))
    before = _OBSERVED.get(instance.id)
    _OBSERVED[instance.id] = seen
    if before is None:
        return counts   # a size is stable only across two checks
    stable = {p: f"{size}:{mtime}" for p, (size, mtime) in seen.items() if before.get(p) == (size, mtime)}
    stored = {row["path"]: _signature(row) for row in _files(conn, instance.id)}
    if any(stored.get(p) != sig for p, sig in stable.items() if not disc_folder_root(p)):
        _scan(conn, instance.id)
        identificar_pendientes(conn, segundos=IDENTIFY_SECONDS, instance_id=instance.id)   # only this folder's
    elif any(stable.get(r["path"]) == _signature(r) and not (_raw(r).get("entrada") or {})
             and _identification_owed(conn, r) for r in _files(conn, instance.id)):
        identificar_pendientes(conn, segundos=IDENTIFY_SECONDS, instance_id=instance.id)   # what the last pass left
    done: list[tuple[dict, dict]] = []
    given: list[tuple[dict, dict]] = []
    in_queue: set[int] = set()
    absent = _absent(conn, instance.id)
    by_date = _paths(conn, _by_date_key(instance.id))
    failure: Optional[Exception] = None

    def paused_targets() -> list[str]:
        return [t for t in rules["trackers"] if trackers.pause_reason(conn, trackers.obtener(t))]

    paused = paused_targets()
    try:
        for row in _files(conn, instance.id):
            signature = _signature(row)
            if stable.get(row["path"]) != signature or disc_folder_root(row["path"]):
                continue   # still being copied, not scanned yet, or a full disc (never from an intake folder)
            mark = _raw(row).get("entrada") or {}
            if not mark and row["path"] in absent:
                # Listed when the folder was turned on, only not in the library at its first check: the same file
                # (`_same_file`; can't tell: it is) was there before. Another one put at that path since is new.
                same_file = _same_file(absent[row["path"]], _identity(row["path"]))
                with _sin_sincronizar(), _RULES:
                    if not _still_stands(conn, instance.id, rules):
                        break
                    if same_file:
                        _write_mark(conn, row["id"], {"estado": PREVIOUS, "firma": signature}, commit=False)
                    absent.pop(row["path"], None)
                    _store_absent(conn, instance.id, absent)
                    conn.commit()
                if same_file:
                    continue
            if mark.get("estado") == PREVIOUS:
                continue   # it was there before: never announced, even if it changes (track edits, a new copy)
            if mark.get("estado") == QUEUED or mark.get("encolando"):
                # Queued is final: the upload itself edits the file (remux, track titles), which doesn't make it new.
                settled = _settle(conn, row, mark)
                if settled.get("encolado"):
                    if mark.get("aviso_pendiente"):
                        done.append((row, settled))
                    continue
            # Marked by a check cut before its notice: announced now. Unless it was judged by rules that changed since
            # (a check that saw them change couldn't always unmark it) and nothing was queued: then it's judged again.
            if mark.get("firma") == signature and mark.get("aviso_pendiente"):
                settled = _settle(conn, row, mark)   # a queue it reached is never queued again
                if settled.get("encolado") or mark.get("generacion") == rules["generacion"]:
                    done.append((row, settled))
                    continue
            # Blocked while a target was paused: judged again once it is resumed, not blocked for good.
            resumed = mark.get("estado") == BLOCKED and any(
                t in rules["trackers"] and t not in paused for t in mark.get("en_pausa") or [])
            if mark.get("firma") == signature and not mark.get("aviso_pendiente") and not resumed and (
                    mark.get("estado") != UNIDENTIFIED or not row["tmdb_id"]):
                continue
            if _identification_owed(conn, row):
                continue   # its search is still to come (a pass cut short, or busy): judged once it has had it
            if mark and any(_sent_to(conn, row["id"], t) for t in rules["trackers"]):
                continue   # changed after it was uploaded (by hand, or by the upload's own edits): not new again
            try:
                result = evaluate(conn, row, rules)
            except (IntegrationError, OSError) as exc:
                logger.warning("Carpeta de entrada «%s»: no se pudo comprobar «%s»: %s", instance.name, row["title"],
                               texto_de_error(exc))
                continue
            except Exception as exc:   # noqa: BLE001 - one file that can't be judged doesn't stop the others
                logger.exception("Carpeta de entrada «%s»: no se pudo comprobar «%s»", instance.name, row["title"])
                failure = failure or exc   # the check still ends as failed, once the rest are judged
                continue
            # «aviso_pendiente» until the notice is stored: a check cut in between announces it next time.
            # «generacion»: the rules it was judged by. A pending mark left by older rules is judged again.
            new_mark = {"estado": result["estado"], "firma": signature, "aviso_pendiente": True,
                        "generacion": rules["generacion"]}
            if result.get("trackers"):
                new_mark["trackers"] = result["trackers"]
            # Read again: a pause that came during this check may be what blocked the file.
            if result["estado"] == BLOCKED and (on_hold := list(dict.fromkeys([*paused, *paused_targets()]))):
                new_mark["en_pausa"] = on_hold
            by_date_only = rules.get("auto_upload") and result["estado"] == READY and row["path"] in by_date
            if by_date_only:
                new_mark["sin_subir_solo"] = i18n.t(
                    "no hay forma de saber si ya estaba al activar la carpeta (vacía, ilegible o en otro disco): "
                    "súbelo tú")
            elif rules.get("auto_upload") and result["estado"] == READY and (
                    _written_before(row, rules) or _in_folder_before(row["path"], rules)):
                # Whatever the baseline said (a share that only showed up later), an old file isn't uploaded alone:
                # one last written before, or whose entry was already there (a share mounted later keeps its ctimes,
                # even for a file whose time a tool moved forward; one copied or moved in gets a new one).
                by_date_only = True
                new_mark["sin_subir_solo"] = i18n.t("es de antes de activar la carpeta de entrada: súbelo tú")
            # Written before anything is queued: a check that can't write it (a library sync started) queues nothing
            # and the next one looks again; once queued, a later failed write can't queue it a second time.
            with _sin_sincronizar(), _RULES:
                if not _still_stands(conn, instance.id, rules):
                    break   # saved or moved while it was checked: the next check judges it by the new rules
                _write_mark(conn, row["id"], new_mark)
            if rules.get("auto_upload") and result["estado"] == READY and not by_date_only:
                try:
                    left: dict[str, str] = {}
                    _queued, why_not = auto_upload(conn, row, rules, result, instance.id, left)
                except RulesChanged:
                    # Judged by rules that no longer stand: unmarked and unannounced, the next check judges it again.
                    try:
                        with _sin_sincronizar():
                            _write_mark(conn, row["id"], None)
                    except SyncAlreadyRunning:
                        pass   # its «generacion» is no longer the rules': the next check judges it again
                    break
                except Exception:   # noqa: BLE001 - whatever stopped it, the file is still announced as ready
                    logger.exception("Carpeta de entrada «%s»: «%s» no se pudo encolar", instance.name, row["title"])
                    why_not = i18n.t("falló al encolarlo (mira el registro)")
                # What the queue really took, by the attempt's batch id, whatever it answered: a failure after its
                # commit reports a tracker as not queued although its job exists, and one that answered «queued»
                # doesn't say the others didn't.
                really = _queued_by_attempt(conn, row)
                if really is None:
                    continue   # can't tell now: the stored mark (batch id, notice owed) is settled next check
                if really.get("encolado"):
                    new_mark.update(estado=QUEUED, encolado=really["encolado"], lote=really["lote"],
                                    trabajos=really.get("trabajos") or [])
                    # Some of them only: why each other one wasn't, for its notice.
                    not_queued = {t: why for t, why in left.items() if t not in really["encolado"]}
                    if not_queued:
                        new_mark["no_encolados"] = not_queued
                else:
                    new_mark["sin_subir_solo"] = why_not or really.get("sin_subir_solo") or i18n.t("No se pudo encolar.")
                    logger.info("Carpeta de entrada «%s»: «%s» no se sube solo: %s", instance.name, row["title"],
                                why_not)
                try:
                    with _sin_sincronizar():
                        _write_mark(conn, row["id"], new_mark)
                except SyncAlreadyRunning:
                    pass   # the first mark stands; the notice below still says what happened
            done.append((row, new_mark))
            logger.info("Carpeta de entrada «%s»: «%s» queda «%s»", instance.name, row["title"], new_mark["estado"])
        if failure is not None:
            raise failure
    finally:
        if done:   # what was marked is announced, even when a later file stopped the check
            given = _notify(conn, instance.name, done, instance.id, in_queue)
    for row, mark in given:   # a notice put off by a sync is counted when it is given
        counts["nuevos"] += 1
        counts["listos"] += mark["estado"] == READY
        counts["encolados"] += row["id"] in in_queue   # as its notice said: not one no longer in the queue
    return counts


def watch_intake_folders(conn: sqlite3.Connection) -> tuple[str, str, Optional[float]]:
    """The «vigilar-carpetas-entrada» task: every intake folder once. The third value is the scheduler's retry_after:
    0 when a library sync put a folder off (the next look a minute later), None for the usual interval."""
    if not _WATCHING.acquire(blocking=False):
        return "busy", i18n.t("Ya se están vigilando las carpetas de entrada"), None
    try:
        return _watch(conn)
    finally:
        _WATCHING.release()


def _folders_to_watch(conn: sqlite3.Connection) -> list[tuple]:
    """The intake folders to look at: enabled manual folders whose intake is on («Activada»). Forgets what was seen
    in any other one, so a folder turned off and on again starts from a first look."""
    from .instances import list_instances

    folders = [(i, rules) for i in list_instances(conn, enabled_only=True) if i.type == "carpeta"
               and (rules := get_rules(conn, i.id))["enabled"]]
    for gone in set(list(_OBSERVED)) - {i.id for i, _ in folders}:   # list(): a check may be adding one meanwhile
        _OBSERVED.pop(gone, None)
    return folders


def nothing_to_watch(conn: sqlite3.Connection) -> Optional[str]:
    """Why the «vigilar-carpetas-entrada» task has nothing to do (no intake folder is set up), else None. The scheduler
    asks this before running it, so an app that doesn't use intake folders doesn't run the task every 5 minutes."""
    return None if _folders_to_watch(conn) else i18n.t("No hay carpetas de entrada")


def _watch(conn: sqlite3.Connection) -> tuple[str, str, Optional[float]]:
    from .library import SyncAlreadyRunning

    folders = _folders_to_watch(conn)
    if not folders:
        return "completed", i18n.t("No hay carpetas de entrada"), None
    totals = {"nuevos": 0, "listos": 0, "encolados": 0}
    errors: list[str] = []
    busy = False
    for instance, rules in folders:
        try:
            for key, value in _check_folder(conn, instance, rules).items():
                totals[key] += value
        except SyncAlreadyRunning:
            busy = True
        except (IntegrationError, OSError, ValueError) as exc:
            errors.append(f"{instance.name}: {texto_de_error(exc)}")
            logger.warning("Carpeta de entrada «%s»: %s", instance.name, texto_de_error(exc))
        except Exception as exc:   # noqa: BLE001 - one folder's failure doesn't stop the others
            errors.append(f"{instance.name}: {texto_de_error(exc)}")
            logger.exception("Carpeta de entrada «%s»: fallo inesperado", instance.name)
    if busy and not totals["nuevos"] and not errors:
        return "busy", i18n.t("Hay una sincronización de biblioteca en marcha"), None
    retry_after = 0.0 if busy else None   # a folder put off is looked at again a minute later, not in 5
    summary = i18n.t("{nuevos} nuevos ({listos} listos para subir, {encolados} encolados) en {carpetas} carpetas de "
                     "entrada", carpetas=len(folders), **totals)
    if errors:
        summary += ". " + "; ".join(errors)
        return ("failed" if len(errors) == len(folders) else "completed"), summary, retry_after
    return "completed", summary, retry_after

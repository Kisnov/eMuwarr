"""Warns once when uploads of yours stop seeding because qBittorrent lost their files or can't read them.

The state only shows while someone looks at it (services/seeding_qbit.py), and a disk that didn't mount or a folder
deleted by hand can go unseen for days, which costs the tracker account. The scheduled task reads qBittorrent's list (no
tracker is asked) and compares it with the previous reading.

One notice for all the uploads found broken in two readings at least MIN_GAP apart: a restart or a disk that takes a
while to mount says nothing. qBittorrent marks a torrent only when it next reads its files, so a dying disk can break
them a few at a time: after a notice, the later ones wait and go together (QUIET). Only «faltan ficheros» and «error»
count. A paused torrent is the user's choice, and one that isn't found may have been taken out on purpose. Of what the
first reading ever finds broken, only the uploads of the last day are news. One seen healthy again can be news later.

State (`seeding.vigilancia`): {"dudosas": {job id: when it was first read broken}, "avisadas": [job ids already told],
"ultimo_aviso": when}.
"""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from ..database import get_json_state, set_json_state
from ..i18n import t
from .seeding_qbit import MENSAJE_SIN_CONFIGURAR, salud_del_seeding

EVENT = "seeding_broken"
STATE_KEY = "seeding.vigilancia"
MIN_GAP = timedelta(minutes=10)
QUIET = timedelta(hours=12)
RECENT = timedelta(days=1)
_BROKEN = frozenset({"faltan_ficheros", "error"})
_HEALTHY = frozenset({"sembrando", "en_cola", "pausado"})
_RUNNING = threading.Lock()


def nothing_to_watch(conn: sqlite3.Connection) -> Optional[str]:
    """Why the task has nothing to do now, or None (database reads only)."""
    from ..integrations.qbittorrent import qbit_configurado
    from .settings import get_setting_canonical
    if not qbit_configurado(get_setting_canonical(conn, "qbit.url"), get_setting_canonical(conn, "qbit.qui_proxy_url")):
        return t(MENSAJE_SIN_CONFIGURAR)
    if not conn.execute("SELECT 1 FROM upload_jobs WHERE status = 'completed' OR torrent_subido = 1 LIMIT 1").fetchone():
        return t("Aún no has subido nada")
    return None


def _compare(state: Optional[dict[str, Any]], broken: set[int], healthy: set[int], known: set[int], recent: set[int],
             now: datetime) -> tuple[set[int], dict[str, Any]]:
    """(the uploads to tell about, the new state). In any other state (checking, moving, not found) an upload keeps what
    was known of it: it is neither fixed nor broken again."""
    first = state is None
    state = state or {}
    told = (set(state.get("avisadas") or []) & known) - healthy
    if first:
        told |= broken - recent
    doubtful = {int(i): since for i, since in (state.get("dudosas") or {}).items()
                if int(i) in known and int(i) not in healthy}
    for job_id in broken - told:
        doubtful.setdefault(job_id, now.isoformat())
    last = state.get("ultimo_aviso")
    news = {i for i, since in doubtful.items() if i in broken and now - datetime.fromisoformat(since) >= MIN_GAP}
    if last and now - datetime.fromisoformat(last) < QUIET:
        news = set()
    return news, {"dudosas": {str(i): since for i, since in sorted(doubtful.items()) if i not in news},
                  "avisadas": sorted(told | news), "ultimo_aviso": now.isoformat() if news else last}


def run_task(conn: sqlite3.Connection, now: Optional[datetime] = None) -> tuple[str, str]:
    """The scheduled task. A second run while one is still reading skips."""
    if not _RUNNING.acquire(blocking=False):
        from .scheduler import ALREADY_RUNNING
        return ALREADY_RUNNING, t("Ya hay una lectura de qBittorrent en marcha.")
    try:
        return _watch(conn, now or datetime.now(timezone.utc))
    except Exception:
        conn.rollback()     # the caller commits its own result on this connection: never the marks without their notice
        raise
    finally:
        _RUNNING.release()


def _watch(conn: sqlite3.Connection, now: datetime) -> tuple[str, str]:
    reason = nothing_to_watch(conn)
    if reason:
        return "skipped", reason
    health = salud_del_seeding(conn, refrescar=True)
    state = get_json_state(conn, STATE_KEY)
    state = state if isinstance(state, dict) else None
    if not health["disponible"]:
        # Not a failure of this task: with the PC or the NAS off it would fail every hour. What was doubtful starts over:
        # what it reads just after coming back may be a disk that isn't mounted yet.
        if state and state.get("dudosas"):
            set_json_state(conn, STATE_KEY, {**state, "dudosas": {}})
            conn.commit()
        return "skipped", health["mensaje"]
    items = {i["job_id"]: i for i in health["items"]}
    broken = {i for i, item in items.items() if item["estado"] in _BROKEN}
    recent = {r[0] for r in conn.execute("SELECT id FROM upload_jobs WHERE julianday(finished_at) >= julianday(?)",
                                         ((now - RECENT).isoformat(),))}
    news, new_state = _compare(state, broken, {i for i, item in items.items() if item["estado"] in _HEALTHY},
                               set(items), recent, now)
    if new_state != state:
        set_json_state(conn, STATE_KEY, new_state)
    # The notice goes in the same transaction as the marks: a restart in between can't keep one without the other. Two
    # uploads can share one torrent (the same one sent again): it counts once, as the latest.
    notice = _note(conn, {items[i]["hash"]: i for i in sorted(news)}.values()) if news else None
    conn.commit()
    if notice:
        from .notification_center import forward_about_uploads
        forward_about_uploads(conn, notice)
    total = len({item["hash"] for item in items.values() if item.get("hash")})
    if broken:
        return "completed", t("Subidas en qBittorrent: {total}. Con archivos perdidos o en error: {n}.", total=total,
                              n=len({items[i]["hash"] for i in broken}))
    return "completed", t("Subidas en qBittorrent: {total}. Ninguna con errores.", total=total)


def bell_takes_the_note_once(conn: sqlite3.Connection) -> None:
    from .notification_center import bell_takes_once
    bell_takes_once(conn, "seeding_en_campana", EVENT)


def _note(conn: sqlite3.Connection, news: Iterable[int]) -> dict[str, Any]:
    from .notification_center import emit_about_uploads
    ids = sorted(news)
    jobs = [dict(r) for start in range(0, len(ids), 500) for r in conn.execute(
        f"SELECT id, title FROM upload_jobs WHERE id IN ({','.join('?' * len(ids[start:start + 500]))}) ORDER BY id",
        ids[start:start + 500])]
    return emit_about_uploads(
        conn, EVENT,
        t("Una subida ha dejado de sembrarse") if len(ids) == 1
        else t("{n} subidas han dejado de sembrarse", n=len(ids)),
        t("qBittorrent no encuentra sus archivos o no puede leerlos. Mira que el disco esté montado y que no se hayan "
          "borrado, y fuerza una comprobación en qBittorrent."), jobs, "warning")

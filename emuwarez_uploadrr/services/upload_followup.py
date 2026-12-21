"""What becomes of an upload on its tracker once it is there: approved, still not listed after some days, or gone.

It compares each accepted reading of «Tus subidas» (services/my_torrents.py, every 6 hours) with the previous one, and
asks the tracker only to confirm what is missing. UNIT3D's API gives neither the moderation status nor its reason: only whether a
torrent is listed. So a removed upload and a rejected one can't be told apart, and the texts never claim to.

A reading is accepted with a few rows short (MIN_SHARE_OF_TOTAL), so one absence proves nothing. An upload is said to be
gone when it was listed, is missing from two readings in a row and its own page (`GET /api/torrents/<id>`) answers 404.
The same page confirms one that never got listed. At most MAX_CONFIRMATIONS pages per tracker and reading; the rest wait
for the next one. Anonymous uploads are never listed under your user, so they are left out. Known limit: one made
anonymous on the tracker («fuera») is not asked about again, so its later removal goes unseen.

State, per tracker (`<tracker>.seguimiento`): {"usuario": whose uploads, "corta": the last reading had fewer rows than
the tracker's total, "marcas": {torrent id: mark}, "fallidas": [torrent ids whose page failed, the longest ago first]}.
"""
from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from ..database import get_json_state, set_json_state
from ..i18n import t
from ..integrations.base import IntegrationError, texto_de_error
from ..integrations.emu import emu_get_torrent
from .settings import ajuste_de_tracker
from .trackers import EMU, Tracker, with_key

logger = logging.getLogger(__name__)

STATE_KEY = "seguimiento"
# eMuwarez approves within a day; three leaves room for a slow weekend.
DAYS_WITHOUT_LISTING = 3
MAX_CONFIRMATIONS = 5

EVENT_APPROVED = "upload_approved"
EVENT_MISSING = "upload_missing"

# Marks of an upload that is not listed. Without one it is pending.
ABSENT = "falta"                # it was listed and one reading didn't bring it: nothing is said yet
GONE = "desaparecida"           # it was listed and its page is gone too
NEVER_LISTED = "sin_aparecer"   # days after uploading it, it has never been listed
OUT_OF_LIST = "fuera"           # its page answers: it exists, only not under your user (made anonymous on the tracker)
SHOWN = "publicada"             # never listed yet, but its page already answers: its approval is still news
OLD = "antigua"                 # already missing at the first reading: confirmed like the rest, without any notice

# Whose first listing is an approval: seen pending (no mark), or confirmed as missing before.
_NOT_YET_APPROVED = (None, NEVER_LISTED, SHOWN)

PENDING = "pendiente"


@dataclass
class Changes:
    """What a reading changed, for `finish` once that reading is committed."""
    jobs: dict[int, dict[str, Any]] = field(default_factory=dict)
    to_confirm: list[tuple[int, str]] = field(default_factory=list)   # (torrent id, why: GONE, NEVER_LISTED or OLD)
    approved: Optional[dict[str, Any]] = None                         # the notice stored with the reading


def _state(conn: sqlite3.Connection, tracker: Tracker, user: str) -> Optional[dict[int, str]]:
    """The marks of `user`'s uploads, or None if this tracker (or this user) has never been followed."""
    state = get_json_state(conn, f"{tracker.id}.{STATE_KEY}")
    if not isinstance(state, dict) or state.get("usuario") != user:
        return None
    return {int(k): v for k, v in (state.get("marcas") or {}).items()}


def _save(conn: sqlite3.Connection, tracker: Tracker, user: str, marks: dict[int, str], short: bool,
          failed: list[int]) -> None:
    set_json_state(conn, f"{tracker.id}.{STATE_KEY}",
                   {"usuario": user, "corta": short, "marcas": {str(k): v for k, v in sorted(marks.items())},
                    "fallidas": failed})


def _was_short(conn: sqlite3.Connection, tracker: Tracker) -> bool:
    return bool((get_json_state(conn, f"{tracker.id}.{STATE_KEY}") or {}).get("corta"))


def _failed(conn: sqlite3.Connection, tracker: Tracker) -> list[int]:
    return [int(i) for i in (get_json_state(conn, f"{tracker.id}.{STATE_KEY}") or {}).get("fallidas") or []]


def marks(conn: sqlite3.Connection) -> dict[str, dict[int, str]]:
    """{tracker: {torrent id: mark}} of the current user of each tracker, once for a whole list of uploads."""
    return {tracker.id: _state(conn, tracker, (ajuste_de_tracker(conn, "username", tracker.id) or "").strip()) or {}
            for tracker in with_key(conn)}


def status(job: dict[str, Any], readings: dict[str, tuple[datetime, frozenset[int]]],
           marked: dict[str, dict[int, str]]) -> Optional[str]:
    """`pendiente`, `sin_aparecer`, `desaparecida`, or None: it is listed, or nothing can be said about it."""
    from .my_torrents import _int, pending_moderation
    if not pending_moderation(job, readings):
        return None
    mark = marked.get(job.get("tracker") or EMU.id, {}).get(_int(job.get("result_torrent_id")))
    if mark is None:
        return PENDING
    return mark if mark in (GONE, NEVER_LISTED) else None


def _finished(job: dict[str, Any]) -> Optional[datetime]:
    try:
        finished = datetime.fromisoformat(str(job.get("finished_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return finished if finished.tzinfo else None


def _jobs(conn: sqlite3.Connection, tracker: Tracker) -> dict[int, dict[str, Any]]:
    """Your uploads to `tracker` that can be followed, by torrent id (the latest one of each)."""
    from .my_torrents import _int, _is_anonymous
    jobs = {}
    for row in conn.execute(
            "SELECT id, title, status, finished_at, result_torrent_id, safe_command_json FROM upload_jobs "
            "WHERE COALESCE(NULLIF(tracker, ''), ?) = ? AND status = 'completed' AND result_torrent_id IS NOT NULL "
            "ORDER BY id", (EMU.id, tracker.id)):
        job = dict(row)
        torrent_id = _int(job["result_torrent_id"])
        if torrent_id is not None and not _is_anonymous(job):
            jobs[torrent_id] = job
    return jobs


def compare(conn: sqlite3.Connection, tracker: Tracker, user: str, *, before: Optional[tuple[datetime, frozenset[int]]],
            listed: Iterable[int], short: bool, now: datetime) -> Changes:
    """Compare the reading about to be stored with the previous one of the same user (`before`, None without one).
    `short`: it has fewer rows than the tracker's total, so what it lacks may just have been missed. It writes the
    marks and the approved ones' notice in the caller's transaction, and asks the tracker nothing."""
    listed = frozenset(listed)
    now = now.astimezone(timezone.utc)
    known = _state(conn, tracker, user)
    was_short = _was_short(conn, tracker)
    jobs = _jobs(conn, tracker)
    # What is listed again, or no longer has an upload here, needs no mark.
    marked = {i: m for i, m in (known or {}).items() if i in jobs and i not in listed}
    changes = Changes(jobs=jobs)
    approved = []
    old = now - timedelta(days=DAYS_WITHOUT_LISTING)
    for torrent_id, job in jobs.items():
        finished = _finished(job)
        if torrent_id in listed:
            # Only one that a previous reading saw missing: without moderation it would be noise on every upload.
            mark = (known or {}).get(torrent_id)
            if (before and finished and finished < before[0] and torrent_id not in before[1]
                    and mark in _NOT_YET_APPROVED and not (mark is None and was_short)):
                approved.append(job)
        elif before and torrent_id in before[1]:
            marked[torrent_id] = ABSENT
        elif marked.get(torrent_id) == ABSENT:
            changes.to_confirm.append((torrent_id, GONE))
        elif marked.get(torrent_id) == OLD:
            changes.to_confirm.append((torrent_id, OLD))
        elif torrent_id not in marked and finished and finished < old:
            if known is None:
                # The first time, every old upload already missing would be news at once.
                marked[torrent_id] = OLD
            changes.to_confirm.append((torrent_id, marked.get(torrent_id, NEVER_LISTED)))
    # The ones that were listed go first, and the old ones last: nobody is waiting for those.
    # Within each group, those whose page failed go behind the rest, the longest ago first: five pages that always fail
    # would otherwise take every confirmation.
    waiting = {torrent_id for torrent_id, _why in changes.to_confirm}
    failed = [i for i in _failed(conn, tracker) if i in waiting] if known is not None else []
    turn = {torrent_id: n for n, torrent_id in enumerate(failed)}
    changes.to_confirm.sort(key=lambda c: (c[1] == OLD, turn.get(c[0], -1), (GONE, NEVER_LISTED, OLD).index(c[1])))
    _save(conn, tracker, user, marked, short, failed)
    if approved:
        title = (t("Subida aprobada en {tracker}", tracker=tracker.nombre) if len(approved) == 1
                 else t("{n} subidas aprobadas en {tracker}", n=len(approved), tracker=tracker.nombre))
        changes.approved = _store(conn, EVENT_APPROVED, title, t("Ya sale en tus subidas del tracker."), approved,
                                  "success")
    return changes


def finish(conn: sqlite3.Connection, tracker: Tracker, user: str, key: str, changes: Changes) -> None:
    """After the reading is committed: tell the chats about the approved ones and confirm the missing ones on the
    tracker. Never raises: the reading is already good."""
    try:
        if changes.approved:
            _forward(conn, changes.approved)
        _confirm(conn, tracker, user, key, changes)
    except Exception:  # noqa: BLE001 — the reading doesn't fail because of its follow-up
        conn.rollback()
        logger.exception("No se pudo seguir el estado de tus subidas en %s", tracker.nombre)


def _confirm(conn: sqlite3.Connection, tracker: Tracker, user: str, key: str, changes: Changes) -> None:
    found: dict[int, str] = {}
    failed: list[int] = []
    gone, never = [], []
    for torrent_id, why in changes.to_confirm[:MAX_CONFIRMATIONS]:
        try:
            emu_get_torrent(key, torrent_id, tracker.url, tracker=tracker.uploadrr, nombre=tracker.nombre,
                            interactiva=False)
            found[torrent_id] = SHOWN if why == NEVER_LISTED else OUT_OF_LIST
        except IntegrationError as exc:
            if exc.status != 404:
                logger.warning("No se pudo confirmar el torrent %s en %s: %s", torrent_id, tracker.nombre,
                               texto_de_error(exc))
                failed.append(torrent_id)
                if exc.status in (None, 401, 403, 429):
                    break       # no usable answer, the key or the budget: likely the same for the rest, next time
                continue        # its page alone: it must not hold back the others
            found[torrent_id] = GONE if why == GONE else NEVER_LISTED
            if why != OLD:
                (gone if why == GONE else never).append(changes.jobs[torrent_id])
    if not found and not failed:
        return
    notices = []
    # The notices go in the same transaction as the marks: a restart in between can't keep one without the other.
    marked = _state(conn, tracker, user)
    if marked is None:
        return
    asked = {*found, *failed}
    _save(conn, tracker, user, {**marked, **found}, _was_short(conn, tracker),
          [i for i in _failed(conn, tracker) if i not in asked] + failed)
    if gone:
        notices.append(_store(
            conn, EVENT_MISSING,
            t("Una subida ya no aparece en {tracker}", tracker=tracker.nombre) if len(gone) == 1
            else t("{n} subidas ya no aparecen en {tracker}", n=len(gone), tracker=tracker.nombre),
            t("Antes salía y ahora el tracker no la encuentra: la habrán retirado o sustituido. Si no has sido tú, mira "
              "tus mensajes allí."), gone, "warning"))
    if never:
        notices.append(_store(
            conn, EVENT_MISSING,
            t("Una subida sigue sin aparecer en {tracker}", tracker=tracker.nombre) if len(never) == 1
            else t("{n} subidas siguen sin aparecer en {tracker}", n=len(never), tracker=tracker.nombre),
            t("Hace más de {days} días que se subió y el tracker aún no la enseña: puede seguir pendiente de moderación o "
              "haber sido rechazada. Mira tus mensajes allí.", days=DAYS_WITHOUT_LISTING), never, "warning"))
    conn.commit()
    for notice in notices:
        _forward(conn, notice)


def _store(conn: sqlite3.Connection, event: str, title: str, body: str, jobs: list[dict[str, Any]],
           level: str) -> dict[str, Any]:
    """The bell's row, in the caller's transaction, and what `_forward` needs after its commit. One upload opens its own
    page; several, Subidas, with their titles in the text."""
    from .notification_center import emit
    names = [str(job.get("title") or f"#{job['id']}") for job in jobs]
    one = len(jobs) == 1
    if not one:
        body = f"{', '.join(names[:5])}{'…' if len(names) > 5 else ''}. {body}"
    content = names[0] if one else None
    stored = emit(conn, event, title, body, level=level, link=None if one else "/uploads",
                  entity_type="upload_job" if one else None, entity_id=jobs[0]["id"] if one else None,
                  content_title=content, commit=False, dispatch=False, announce=False)
    return {"event_type": event, "title": title, "body": body, "level": level, "content_title": content,
            "stored": bool(stored)}


def _forward(conn: sqlite3.Connection, notice: dict[str, Any]) -> None:
    from .notification_center import app_link, forward
    forward(conn, link=app_link(conn, "/uploads"), **notice)


_BELL_KEY = "seguimiento_en_campana"


def bell_takes_the_notes_once(conn: sqlite3.Connection) -> None:
    """Add the two notices to a bell whose events were already chosen, once, as services/screenshot_health.py does with
    its own: a user who takes them out later keeps them out."""
    from ..database import activar_evento_en_la_campana, get_state, set_state
    if get_state(conn, _BELL_KEY):
        return
    for event in (EVENT_APPROVED, EVENT_MISSING):
        activar_evento_en_la_campana(conn, event)
    set_state(conn, _BELL_KEY, "1")
    conn.commit()

"""Tus subidas en eMuwarez y en cada otro tracker con clave: seeders, leechers y veces completada de cada una, y cuánto
se han bajado esta semana.

Una pasada pide a cada tracker `/api/torrents/filter?uploader=<tu usuario allí>` de 100 en 100 (una llamada por cada 100
subidas, como un recorrido largo del limitador, con el cupo de ese tracker) cada 6 horas, con la tarea «Leer tus subidas
en eMuwarez». No corre con una subida en
marcha, como el catálogo: Uploadrr gasta llamadas de la misma clave (pasa por el mismo limitador). eMuwarez guarda
cada consulta unos minutos, así que pedirla más a menudo no daría cifras más frescas.

UNIT3D no da las subidas anónimas al buscar por usuario, así que no salen. Tampoco las que siguen pendientes de
moderación (en eMuwarez, hasta que un moderador las aprueba, a veces un día): `pending_moderation` lo deduce de
eso, con la lectura del tracker de cada subida, sin pedir nada más. Lo que cambia de una lectura a la siguiente (una
aprobada, una que ya no sale) lo sigue services/upload_followup.py.
"""
from __future__ import annotations

import json
import logging
import shlex
import sqlite3
import threading
from datetime import datetime, timedelta
from typing import Any, Optional

from ..database import get_json_state, set_json_state
from ..i18n import N_, t
from ..integrations.base import IntegrationError, error_inesperado, texto_de_error
from ..integrations.emu import emu_fetch_all_torrents
from . import upload_followup
from .trackers import EMU, Tracker, no_key_reason, with_key
from .settings import ajuste_de_tracker

logger = logging.getLogger(__name__)

STATE_KEY = "mis_torrents"  # the state key is `<tracker>.mis_torrents`; eMuwarez's is the original one
RETENTION_DAYS = 90
WEEK_DAYS = 7
# 2.000 subidas: de sobra, y un tope por si el filtro no se aplicara y llegara el catálogo entero. Si se llega, la
# lectura no está completa y no se guarda (borraría las que faltan).
MAX_PAGES = 20
PER_PAGE = 100
MIN_SHARE_OF_TOTAL = 0.9
# From this many saved uploads on, an answer without any is taken as the tracker's fault, not as all of them removed.
MIN_LIST_NOT_EMPTIED_AT_ONCE = 3

# «Ejecutar ahora» y el reloj no leen a la vez: los dos sustituirían la lista entera.
_READING = threading.Lock()


def _int(value: Any) -> Optional[int]:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _row(torrent: dict[str, Any]) -> Optional[tuple]:
    a = torrent.get("attributes") or {}
    torrent_id = _int(torrent.get("id"))
    if torrent_id is None or not a.get("name"):
        return None
    freeleech = a.get("freeleech")
    return (torrent_id, str(a["name"]), _int(a.get("size")), a.get("created_at"), _int(a.get("seeders")),
            _int(a.get("leechers")), _int(a.get("times_completed")),
            str(freeleech) if freeleech not in (None, "", "0%") else None, 1 if a.get("double_upload") else 0)


def sync(conn: sqlite3.Connection, now: Optional[datetime] = None) -> tuple[str, str]:
    """Lee tus subidas en cada tracker con clave, y guarda la foto de hoy de cada uno. Devuelve
    (estado, resumen) para la tarea programada; `busy` con una subida en marcha o con otra lectura en curso, para
    reintentarlo en el siguiente minuto. Un tracker que falla no para a los demás ni borra lo suyo."""
    from .emu_catalog import motivo_subida_en_marcha

    if not _READING.acquire(blocking=False):
        return "busy", t("Ya hay una lectura de tus subidas en marcha")
    try:
        reason = motivo_subida_en_marcha(conn)
        if reason:
            return "busy", reason
        readings = [(t, *_read(conn, now, t)) for t in with_key(conn)]
    finally:
        _READING.release()
    if not readings:
        return "skipped", no_key_reason(conn)
    if len(readings) == 1:
        return readings[0][1:]
    states = {state for _, state, _ in readings}
    state = "failed" if "failed" in states else "completed" if "completed" in states else "skipped"
    return state, " · ".join(f"{t.nombre}: {text}" for t, _, text in readings)


def _read(conn: sqlite3.Connection, now: Optional[datetime], tracker: Tracker) -> tuple[str, str]:
    """_sincronizar sin que una respuesta rara de un tracker deje sin leer a los siguientes."""
    try:
        return _sync(conn, now, tracker)
    except Exception as exc:  # noqa: BLE001 — se cuenta en el resumen de la tarea
        conn.rollback()
        return "failed", error_inesperado(exc, N_("No se pudieron leer tus subidas"))


def _sync(conn: sqlite3.Connection, now: Optional[datetime], tracker: Tracker) -> tuple[str, str]:
    key = (ajuste_de_tracker(conn, "api_key", tracker.id) or "").strip()
    user = (ajuste_de_tracker(conn, "username", tracker.id) or "").strip()
    if not key:
        return "skipped", t("Sin API key de {nombre} en Configuración", nombre=tracker.nombre)
    if not user:
        return "skipped", t("Aún no se sabe tu usuario de {nombre}: sale de la primera lectura de tu cuenta",
                            nombre=tracker.nombre)
    reported = {}
    try:
        torrents = emu_fetch_all_torrents(key, tracker.url, uploader=user, per_page=PER_PAGE,
                                          max_pages=MAX_PAGES, tracker=tracker.uploadrr,
                                          progress=lambda _p, _u, _n, total: reported.update(total=total))
    except IntegrationError as exc:
        return "failed", texto_de_error(exc)
    if len(torrents) >= MAX_PAGES * PER_PAGE:
        return "failed", t("Tienes {n} subidas o más y la lectura se corta ahí: no se guarda, para no borrar las que "
                           "faltan", n=MAX_PAGES * PER_PAGE)
    # Una por torrent: una subida nueva mientras se pagina repite un id, y la clave primaria tumbaba la lectura entera.
    rows = list({f[0]: f for f in map(_row, torrents) if f}.values())
    # La lista sustituye a la guardada: una que se queda muy corta frente al total del tracker borraría las que
    # faltan. Con margen: el total puede moverse mientras se pagina.
    if len(rows) < (reported.get("total") or 0) * MIN_SHARE_OF_TOTAL:
        return "failed", t("La lectura está incompleta ({n} de {total} subidas): se conserva la anterior",
                           n=len(rows), total=reported["total"])

    before = _reading(conn, tracker)
    # A tracker that is closing or broken can answer 200 with no uploads and a total of 0: the check above takes it, and
    # the list, all that is left to send those uploads elsewhere, would go. A list of one or two may really have emptied.
    if not rows and before and len(before[1]) >= MIN_LIST_NOT_EMPTIED_AT_ONCE:
        return "failed", t("El tracker no ha devuelto ninguna de tus {n} subidas: se conserva la lista anterior",
                           n=len(before[1]))

    now = now or datetime.now()
    day = now.strftime("%Y-%m-%d")
    try:
        # La lista es entera cada vez: lo que ya no sale es que se ha borrado del tracker.
        conn.execute("DELETE FROM emu_mis_torrents WHERE tracker = ?", (tracker.id,))
        conn.executemany(
            """INSERT INTO emu_mis_torrents (tracker, torrent_id, nombre, tamano, subido_at, seeders, leechers,
                   completados, freeleech, doble_subida) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [(tracker.id, *f) for f in rows])
        conn.executemany(
            """INSERT INTO emu_mis_torrents_dia (tracker, dia, torrent_id, seeders, leechers, completados)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(tracker, torrent_id, dia) DO UPDATE SET seeders = excluded.seeders,
                   leechers = excluded.leechers, completados = excluded.completados""",
            [(tracker.id, day, f[0], f[4], f[5], f[6]) for f in rows])
        conn.execute("DELETE FROM emu_mis_torrents_dia WHERE tracker = ? AND dia < ?",
                     (tracker.id, (now - timedelta(days=RETENTION_DAYS)).strftime("%Y-%m-%d")))
        conn.execute(
            "DELETE FROM emu_mis_torrents_dia WHERE tracker = ? AND torrent_id NOT IN "
            "(SELECT torrent_id FROM emu_mis_torrents WHERE tracker = ?)", (tracker.id, tracker.id))
        # Con su zona: la interfaz lee una hora sin zona como UTC.
        set_json_state(conn, f"{tracker.id}.{STATE_KEY}",
                       {"leido_at": now.astimezone().isoformat(timespec="seconds"), "usuario": user})
        changes = upload_followup.compare(conn, tracker, user, before=before, listed=(f[0] for f in rows),
                                          short=len(rows) < (reported.get("total") or 0), now=now)
        conn.commit()
    except Exception as exc:
        conn.rollback()   # a medias no: se queda la lectura anterior entera
        # Como fallo de este tracker: los demás se leen igual.
        logger.exception("No se pudieron guardar tus subidas de %s", tracker.nombre)
        return "failed", t("No se pudieron guardar: {error}", error=texto_de_error(exc))
    upload_followup.finish(conn, tracker, user, key, changes)
    no_seeders = sum(1 for f in rows if f[4] == 0)
    return "completed", t("{n} subidas, {sin} sin seeders", n=len(rows), sin=no_seeders)


def _current_state(conn: sqlite3.Connection, tracker: Tracker) -> Optional[dict[str, Any]]:
    """El estado de la última lectura en `tracker`, o None si no hay una del usuario de sus ajustes."""
    state = get_json_state(conn, f"{tracker.id}.{STATE_KEY}") or {}
    user = (ajuste_de_tracker(conn, "username", tracker.id) or "").strip()
    return state if state.get("leido_at") and state.get("usuario") == user else None


def reading_of(conn: sqlite3.Connection, tracker: Tracker) -> Optional[dict[str, Any]]:
    """The state of the last reading of your uploads on `tracker` (`leido_at`, `usuario`), or None without one of the
    user in its settings."""
    return _current_state(conn, tracker)


def _reading(conn: sqlite3.Connection, tracker: Tracker) -> Optional[tuple[datetime, frozenset[int]]]:
    """(cuándo, ids) de la última lectura del usuario de ahora en `tracker`, o None si no hay."""
    state = _current_state(conn, tracker)
    if not state:
        return None
    ids = frozenset(row[0] for row in conn.execute(
        "SELECT torrent_id FROM emu_mis_torrents WHERE tracker = ?", (tracker.id,)))
    return datetime.fromisoformat(state["leido_at"]).astimezone(), ids


def reading_for_moderation(conn: sqlite3.Connection) -> dict[str, tuple[datetime, frozenset[int]]]:
    """{tracker: (when, ids)} of the last reading of your uploads on each tracker that has one, for `pending_moderation`;
    asked once for the whole uploads list. Not of a paused tracker, or one without its key: nothing would ever clear
    what an old reading says."""
    readings = {tracker.id: _reading(conn, tracker) for tracker in with_key(conn)}
    return {tracker_id: reading for tracker_id, reading in readings.items() if reading}


def _is_anonymous(job: dict[str, Any]) -> bool:
    """Si se subió con `-a`: eMuwarez no la da al buscar por usuario, salga o no de moderación."""
    try:
        text = json.loads(job.get("safe_command_json") or "{}").get("args_preview") or ""
    except (ValueError, AttributeError):
        return False
    try:
        return "-a" in shlex.split(text)
    except ValueError:
        return "-a" in text.split()


def pending_moderation(job: dict[str, Any], readings: dict[str, tuple[datetime, frozenset[int]]]) -> bool:
    """Una subida completada, con su torrent en el tracker y no anónima, que no sale en una lectura de tus subidas en ese
    tracker hecha después de terminar: UNIT3D no da las que un moderador aún no ha aprobado. Una rechazada o borrada se
    ve igual, y una recién aprobada sigue así hasta la lectura siguiente (cada 6 horas)."""
    reading = readings.get(job.get("tracker") or EMU.id)
    if reading is None or job.get("status") != "completed" or _is_anonymous(job):
        return False
    torrent_id = _int(job.get("result_torrent_id"))
    try:
        finished = datetime.fromisoformat(str(job.get("finished_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return False
    if torrent_id is None or finished.tzinfo is None:
        return False
    fetched_at, ids = reading
    return finished < fetched_at and torrent_id not in ids


def _local_day(iso_date: Optional[str]) -> str:
    """El día local (el de las fotos) de una fecha ISO con zona, como el `created_at` de UNIT3D («…Z»)."""
    try:
        return datetime.fromisoformat((iso_date or "").replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d")
    except ValueError:
        return ""


EMPTY = {"subidas": 0, "seeders": 0, "leechers": 0, "completados": 0, "completados_semana": None, "sin_seeders": 0}


def summary(conn: sqlite3.Connection, tracker: Tracker = EMU) -> dict[str, Any]:
    """Tus subidas en `tracker` de la última lectura, con lo completado en los 7 días anteriores a esa lectura, y sus
    totales. Lo de la semana es la diferencia con la foto del día de corte; un torrent subido ese día o después, sin foto
    de entonces, cuenta entero, y uno más antiguo sin foto de ese día queda a None. Si la lectura es de otro usuario que
    el de Ajustes, no se enseña. `url` es la del tracker, para enlazar cada ficha."""
    state = _current_state(conn, tracker)
    if not state:
        return {"leido_at": None, "url": tracker.url, "torrents": [], "totales": dict(EMPTY)}
    fetched = datetime.fromisoformat(state["leido_at"]).astimezone()
    cutoff = (fetched - timedelta(days=WEEK_DAYS)).strftime("%Y-%m-%d")
    rows = [dict(f) for f in conn.execute(
        """SELECT t.torrent_id, t.nombre, t.tamano, t.subido_at, t.seeders, t.leechers, t.completados, t.freeleech,
                  t.doble_subida,
                  (SELECT d.completados FROM emu_mis_torrents_dia d
                    WHERE d.tracker = t.tracker AND d.torrent_id = t.torrent_id AND d.dia = ?) AS completados_antes
           FROM emu_mis_torrents t WHERE t.tracker = ?
           ORDER BY t.completados DESC, t.torrent_id DESC""", (cutoff, tracker.id))]
    for f in rows:
        before = f.pop("completados_antes")
        if before is None and _local_day(f["subido_at"]) >= cutoff:
            before = 0
        f["completados_semana"] = (f["completados"] - before
                                   if f["completados"] is not None and before is not None else None)
        f["doble_subida"] = bool(f["doble_subida"])
    week = [f["completados_semana"] for f in rows if f["completados_semana"] is not None]
    return {
        "leido_at": state["leido_at"],
        "url": tracker.url,
        "torrents": rows,
        "totales": {
            "subidas": len(rows),
            "seeders": sum(f["seeders"] or 0 for f in rows),
            "leechers": sum(f["leechers"] or 0 for f in rows),
            "completados": sum(f["completados"] or 0 for f in rows),
            "completados_semana": sum(week) if week else None,
            "sin_seeders": sum(1 for f in rows if f["seeders"] == 0),
        },
    }

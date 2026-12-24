"""Historial de tu cuenta en cada tracker: una instantánea al día, para dibujar su evolución en Estadísticas.

Sale de lo que ya trae la lectura del perfil (emu_profile, cada hora con la tarea «Leer tu cuenta»): sin
llamadas nuevas al tracker. El día es el local del servidor (TZ del contenedor, la misma que usan las tareas
programadas): así «hoy» es el día del usuario y no el UTC. Cada lectura sobrescribe la fila del día, de modo que gana el
último valor.
"""
from __future__ import annotations

import logging
import re
import sqlite3
from datetime import datetime, timedelta
from statistics import median
from typing import Any, Optional

from . import my_torrents
from .settings import is_paused
from .trackers import EMU, TRACKERS, Tracker, hold_reason, para_subir

logger = logging.getLogger(__name__)

RETENTION_DAYS = 730
MAX_DAYS = 730
# Los ritmos salen de la última semana: lo bastante reciente para que cuente lo que haces ahora.
RATES_WINDOW_DAYS = 7

_POWER = {"": 0, "K": 1, "M": 2, "G": 3, "T": 4, "P": 5}
_SIZE = re.compile(r"^\s*(-?\d[\d,]*(?:\.\d+)?)\s*([KMGTP]?)i?B\s*$", re.I)
_COLUMNS = ("ratio", "subido_bytes", "bajado_bytes", "bonus", "buffer_bytes", "seeding", "leeching",
            "hit_and_runs", "grupo")


def bytes_from_text(text: Any) -> Optional[int]:
    """«1.2 TiB» (como lo escribe UNIT3D; el buffer puede ser negativo) a bytes; None si no es un tamaño.
    Un número ya son bytes: así lo devuelve la próxima versión de UNIT3D."""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return round(text)
    m = _SIZE.match(text) if isinstance(text, str) else None
    if not m:
        return None
    return round(float(m.group(1).replace(",", "")) * 1024 ** _POWER[m.group(2).upper()])


def _number(value: Any) -> Optional[float]:
    """«4.1» o «12345.50» a número; None si no lo es (el ratio puede ser «∞»)."""
    try:
        n = float(str(value).replace(",", ""))
    except ValueError:
        return None
    return n if n == n and abs(n) != float("inf") else None


def _int(value: Any) -> Optional[int]:
    n = _number(value)
    return None if n is None else round(n)


def save_snapshot(conn: sqlite3.Connection, data: dict[str, Any], now: Optional[datetime] = None, *,
                  tracker: Tracker = EMU) -> None:
    """Escribe la instantánea de hoy de `tracker` con el perfil recién leído y poda lo que pase de la retención.
    No hace commit (lo hace quien guarda el perfil) y nunca lanza: el historial no puede romper la lectura."""
    try:
        now = now or datetime.now()
        group = data.get("group")
        values = (_number(data.get("ratio")), bytes_from_text(data.get("uploaded")),
                  bytes_from_text(data.get("downloaded")), _number(data.get("seedbonus")),
                  bytes_from_text(data.get("buffer")), _int(data.get("seeding")), _int(data.get("leeching")),
                  _int(data.get("hit_and_runs")), str(group) if group else None)
        user = data.get("username") or None
        names = ", ".join(_COLUMNS)
        conn.execute(
            f"""INSERT INTO perfil_historial (tracker, dia, {names}, usuario, actualizado_at)
                VALUES ({", ".join("?" * (len(_COLUMNS) + 4))})
                ON CONFLICT(tracker, dia) DO UPDATE SET {", ".join(f"{c} = excluded.{c}" for c in _COLUMNS)},
                    usuario = excluded.usuario, actualizado_at = excluded.actualizado_at""",
            (tracker.id, now.strftime("%Y-%m-%d"), *values, user, now.isoformat(timespec="seconds")),
        )
        # El historial es de una cuenta: si el perfil es de otro usuario (otra clave), lo anterior no se mezcla. Va
        # después de escribir la de hoy: si esa falla, no se ha borrado nada.
        if user:
            conn.execute("DELETE FROM perfil_historial WHERE tracker = ? AND usuario IS NOT NULL AND usuario != ?",
                         (tracker.id, user))
        conn.execute("DELETE FROM perfil_historial WHERE tracker = ? AND dia < ?",
                     (tracker.id, (now - timedelta(days=RETENTION_DAYS)).strftime("%Y-%m-%d")))
    except Exception:
        logger.warning("No se pudo guardar la instantánea de la cuenta", exc_info=True)


def account_series(conn: sqlite3.Connection, days: int, now: Optional[datetime] = None, *,
                   tracker: Tracker = EMU) -> list[dict[str, Any]]:
    """Las instantáneas de `tracker` de los últimos `dias` días (hoy incluido), de la más antigua a la más reciente.
    Those of a paused or closed tracker count back from its last one: from today they would run out."""
    last = now or datetime.now()
    if tracker.closed or is_paused(conn, tracker):
        day = conn.execute("SELECT MAX(dia) FROM perfil_historial WHERE tracker = ?", (tracker.id,)).fetchone()[0]
        last = datetime.strptime(day, "%Y-%m-%d") if day else last
    since = (last - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    rows = conn.execute(
        f"SELECT dia, {', '.join(_COLUMNS)} FROM perfil_historial WHERE tracker = ? AND dia >= ? ORDER BY dia",
        (tracker.id, since))
    return [dict(f) for f in rows]


def trackers_with_figures(conn: sqlite3.Connection) -> list[dict[str, str]]:
    """The trackers whose account there is something to say about: those you can upload to and, after them, the paused
    or closed ones that left snapshots or a reading of your uploads. With none of those, eMuwarez if it is on hold: the
    page shows it by default, and must not say it is about to be read."""
    active = para_subir(conn)
    rows = [{"id": tr.id, "nombre": tr.nombre, "status": "active"} for tr in active]
    for tr in TRACKERS.values():
        if hold_reason(conn, tr):
            if my_torrents.reading_of(conn, tr) or conn.execute(
                    "SELECT 1 FROM perfil_historial WHERE tracker = ? LIMIT 1", (tr.id,)).fetchone():
                rows.append({"id": tr.id, "nombre": tr.nombre, "status": "closed" if tr.closed else "paused"})
    if not rows and hold_reason(conn, EMU):
        rows.append({"id": EMU.id, "nombre": EMU.nombre, "status": "closed" if EMU.closed else "paused"})
    return rows


def account_rates(conn: sqlite3.Connection, now: Optional[datetime] = None, *,
                  tracker: Tracker = EMU) -> dict[str, Any]:
    """Cuánto sube tu cuenta al día (subido, bajado) y cuánto bonus ganas por hora, de las instantáneas de la última
    semana. Cada tramo entre dos instantáneas seguidas da un ritmo, y se toma la mediana: un tramo con una compra en la
    tienda de bonus (el bonus baja y el subido salta) no tuerce la cifra. En el bonus no cuentan los tramos en los que
    bajó, que son gasto y no lo que ganas. None donde no hay al menos un tramo."""
    since = ((now or datetime.now()) - timedelta(days=RATES_WINDOW_DAYS)).strftime("%Y-%m-%d")
    rows = [dict(f) for f in conn.execute(
        """SELECT actualizado_at, subido_bytes, bajado_bytes, bonus
           FROM perfil_historial WHERE tracker = ? AND dia >= ? ORDER BY dia""", (tracker.id, since))]

    def per_hour(field: str, uploads_only: bool = False) -> Optional[float]:
        spans = []
        for before, after in zip(rows, rows[1:]):
            try:
                hours = (datetime.fromisoformat(after["actualizado_at"])
                         - datetime.fromisoformat(before["actualizado_at"])).total_seconds() / 3600
            except (TypeError, ValueError):
                continue
            if hours < 1 or before[field] is None or after[field] is None:
                continue
            change = after[field] - before[field]
            if uploads_only and change < 0:
                continue
            spans.append(change / hours)
        return median(spans) if spans else None

    def per_day(field: str) -> Optional[int]:
        rate = per_hour(field)
        return None if rate is None else round(rate * 24)

    bonus = per_hour("bonus", uploads_only=True)
    return {
        "dias": RATES_WINDOW_DAYS,
        "subido_dia": per_day("subido_bytes"),
        "bajado_dia": per_day("bajado_bytes"),
        "bonus_hora": None if bonus is None else round(bonus, 2),
    }

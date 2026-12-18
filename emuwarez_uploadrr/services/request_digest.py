"""The daily request digest for Discord/Telegram (Ajustes → Notificaciones → «Un resumen al día»).

With it on, a request you can fill («Contenido compatible», «Petición nueva lista para subir») still lands in the
bell at once, but is not sent outside: its id is noted here, and the «Resumen de peticiones» task sends one message
a day with every noted request that is still open and still yours to fill, each with its «Subir» link when
eMuwarr's address is set. Only ids are kept: titles and states are read when the digest goes out.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from typing import Iterable

from ..database import get_state, set_state
from ..i18n import t
from .ajustes_registro import AVISO_PETICIONES_RESUMEN
from .settings import leer_ajuste
from .trackers import EMU, TRACKERS

_log = logging.getLogger("emuwarez.notifications")

PENDIENTES_KEY = "notify.peticiones.resumen_pendiente"
# The event types whose channels get the digest: a channel that sends either of them sends the digest instead.
EVENTOS_DEL_RESUMEN = frozenset({"request_match_found", "request_new_ready"})
# Bounded: a first sync can find thousands of compatible requests, and the digest names only the first ones.
MAX_PENDIENTES = 2000
MAX_EN_EL_MENSAJE = 10  # Discord takes at most 2000 characters per message
_MAX_TITULO = 90


def resumen_activo(conn: sqlite3.Connection) -> bool:
    return leer_ajuste(conn, "notify_peticiones_modo") == AVISO_PETICIONES_RESUMEN


def _pendientes(conn: sqlite3.Connection) -> list[int]:
    try:
        valor = json.loads(get_state(conn, PENDIENTES_KEY) or "[]")
    except (TypeError, ValueError):
        return []
    return [int(i) for i in valor if isinstance(i, int)] if isinstance(valor, list) else []


def apuntar(conn: sqlite3.Connection, ids: Iterable[int]) -> None:
    """Note requests for the next digest, oldest first, each once. Commits."""
    ids = [int(i) for i in ids]
    if not ids:
        return
    vistos = _pendientes(conn)
    ya = set(vistos)
    nuevos = [i for i in dict.fromkeys(ids) if i not in ya]
    if not nuevos:
        return
    set_state(conn, PENDIENTES_KEY, json.dumps((vistos + nuevos)[-MAX_PENDIENTES:]))
    conn.commit()


def _nombre_tracker(tracker_id: str | None) -> str:
    return "" if tracker_id in (None, EMU.id) or tracker_id not in TRACKERS else TRACKERS[tracker_id].nombre


def _titulo(texto: str) -> str:
    # Written by any user of the tracker: an «@everyone» must not ping the whole Discord channel, and a very long one
    # must not push the message past Discord's limit.
    texto = texto if len(texto) <= _MAX_TITULO else texto[:_MAX_TITULO - 1] + "…"
    return texto.replace("@", "@" + chr(0x200B))


def enviar_resumen(conn: sqlite3.Connection) -> tuple[str, str]:
    """Send the digest and empty the list. Returns (status, summary) for the task's log."""
    from .notification_center import app_link, send_outside
    from .requests import _compatible_request_ids

    ids = _pendientes(conn)
    if not ids:
        return "completed", t("No hay peticiones nuevas que resumir")
    # Emptied before sending: if sending fails halfway, better no digest than the same one every day.
    set_state(conn, PENDIENTES_KEY, "[]")
    conn.commit()
    # Only what is still open (a closed request is deleted at the next sync) and still yours to fill.
    vigentes = _compatible_request_ids(conn)
    filas = conn.execute(
        "SELECT id, title, tracker FROM request_items WHERE id IN (SELECT value FROM json_each(?))",
        (json.dumps([i for i in ids if i in vigentes]),),
    ).fetchall()
    por_id = {int(f["id"]): f for f in filas}
    orden = [por_id[i] for i in ids if i in por_id]
    if not orden:
        return "completed", t("Ninguna de las peticiones apuntadas se puede rellenar ya")

    lineas = [
        "📢 " + t("Resumen de peticiones"),
        t("Puedes rellenar una petición:") if len(orden) == 1
        else t("Puedes rellenar {n} peticiones:", n=len(orden)),
    ]
    for fila in orden[:MAX_EN_EL_MENSAJE]:
        nombre = _nombre_tracker(fila["tracker"])
        linea = f"• «{_titulo(fila['title'] or t('Petición #{rid}', rid=fila['id']))}»"
        if nombre:
            linea += f" ({nombre})"
        enlace = app_link(conn, f"/requests/{fila['id']}?subir=1")
        if enlace:
            linea += f"\n  ⬆️ {enlace}"
        lineas.append(linea)
    resto = len(orden) - MAX_EN_EL_MENSAJE
    if resto > 0:
        lineas.append(t("Y {resto} más.", resto=resto))
    todas = app_link(conn, "/requests")
    if todas:
        lineas.append(t("Todas en Peticiones: {url}", url=todas))
    send_outside(conn, set(EVENTOS_DEL_RESUMEN), "\n".join(lineas))
    return "completed", t("Resumen enviado con {n} peticiones", n=len(orden))


__all__ = ["EVENTOS_DEL_RESUMEN", "PENDIENTES_KEY", "apuntar", "enviar_resumen", "resumen_activo"]

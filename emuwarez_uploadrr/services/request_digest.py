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
from contextlib import contextmanager
from typing import Iterable, Iterator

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
MAX_EN_EL_MENSAJE = 10
_MAX_TITULO = 90
# Discord takes at most 2000 characters per message (Telegram 4096): whole lines are dropped past this, with a
# «Y N más» line instead, so a long address or long titles never get the digest refused.
MAX_CARACTERES = 1900


def resumen_activo(conn: sqlite3.Connection) -> bool:
    return leer_ajuste(conn, "notify_peticiones_modo") == AVISO_PETICIONES_RESUMEN


@contextmanager
def _bloqueo(conn: sqlite3.Connection) -> Iterator[None]:
    """Read and rewrite the pending list as one write transaction: a sync noting requests (its thread) and the digest
    emptying the list (the scheduler's) must not overwrite each other. Commits what the connection had pending first."""
    conn.commit()
    previo = conn.isolation_level
    conn.isolation_level = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.isolation_level = previo


def _pendientes(conn: sqlite3.Connection) -> list[int]:
    try:
        valor = json.loads(get_state(conn, PENDIENTES_KEY) or "[]")
    except (TypeError, ValueError):
        return []
    return [int(i) for i in valor if isinstance(i, int)] if isinstance(valor, list) else []


def apuntar(conn: sqlite3.Connection, ids: Iterable[int]) -> None:
    """Note requests for the next digest, oldest first, each once. Commits. Never raises: a locked database must not
    cost the bell notice that comes right after."""
    ids = [int(i) for i in ids]
    if not ids:
        return
    try:
        with _bloqueo(conn):
            vistos = _pendientes(conn)
            ya = set(vistos)
            nuevos = [i for i in dict.fromkeys(ids) if i not in ya]
            if nuevos:
                set_state(conn, PENDIENTES_KEY, json.dumps((vistos + nuevos)[-MAX_PENDIENTES:]))
    except Exception:
        _log.exception("No se pudieron apuntar peticiones para el resumen diario")


def _nombre_tracker(tracker_id: str | None) -> str:
    return "" if tracker_id in (None, EMU.id) or tracker_id not in TRACKERS else TRACKERS[tracker_id].nombre


def sin_menciones(texto: "str | None") -> str:
    """A title any user of the tracker wrote, safe for Discord: an «@everyone» in it must not ping the channel."""
    return (texto or "").replace("@", "@" + chr(0x200B))


def titulo_corto(texto: "str | None") -> str:
    """`sin_menciones`, and short enough that a few of them can't push a message past Discord's limit."""
    texto = texto or ""
    return sin_menciones(texto if len(texto) <= _MAX_TITULO else texto[:_MAX_TITULO - 1] + "…")


def nothing_to_send(conn: sqlite3.Connection) -> "str | None":
    """Why the digest task has nothing to do (no request is noted), else None. With the digest off and requests still
    noted it does run once: that run drops them (see `enviar_resumen`)."""
    if _pendientes(conn):
        return None
    return (t("No hay peticiones nuevas que resumir") if resumen_activo(conn)
            else t("El resumen diario está desactivado (Ajustes → Notificaciones)"))


def enviar_resumen(conn: sqlite3.Connection) -> tuple[str, str]:
    """Send the digest and empty the list. Returns (status, summary) for the task's log."""
    from .notification_center import app_link, send_outside
    from .requests import _compatible_request_ids

    # Taken out before sending, so a sync noting more meanwhile keeps them for the next digest; put back if no
    # channel took it.
    activo = resumen_activo(conn)
    with _bloqueo(conn):
        ids = _pendientes(conn)
        # Only what is still open (a closed request is deleted at the next sync) and still yours to fill.
        vigentes = _compatible_request_ids(conn) if ids and activo else set()
        # Those of a paused tracker stay noted for the first digest after it is resumed.
        waiting = _compatible_request_ids(conn, with_paused=True) - vigentes if ids and activo else set()
        if ids:
            set_state(conn, PENDIENTES_KEY, json.dumps([i for i in ids if i in waiting]))
    # Back to «al momento»: what was noted before was meant for a digest that no longer exists; it is dropped, not
    # sent late.
    if not activo:
        return "completed", t("El resumen diario está desactivado (Ajustes → Notificaciones)")
    if not ids:
        return "completed", t("No hay peticiones nuevas que resumir")
    filas = conn.execute(
        "SELECT id, title, tracker FROM request_items WHERE id IN (SELECT value FROM json_each(?))",
        (json.dumps([i for i in ids if i in vigentes]),),
    ).fetchall()
    por_id = {int(f["id"]): f for f in filas}
    orden = [por_id[i] for i in ids if i in por_id]
    if not orden:
        return "completed", t("Ninguna de las peticiones apuntadas se puede rellenar ya")

    cabecera = [
        "📢 " + t("Resumen de peticiones"),
        t("Puedes rellenar una petición:") if len(orden) == 1
        else t("Puedes rellenar {n} peticiones:", n=len(orden)),
    ]
    todas = app_link(conn, "/requests")
    pie = [t("Todas en Peticiones: {url}", url=todas)] if todas else []
    cuerpo: list[str] = []
    for fila in orden[:MAX_EN_EL_MENSAJE]:
        nombre = _nombre_tracker(fila["tracker"])
        linea = f"• «{titulo_corto(fila['title'] or t('Petición #{rid}', rid=fila['id']))}»"
        if nombre:
            linea += f" ({nombre})"
        enlace = app_link(conn, f"/requests/{fila['id']}?subir=1")
        if enlace:
            linea += f"\n  ⬆️ {enlace}"
        cuerpo.append(linea)

    def mensaje(n: int) -> str:
        resto = len(orden) - n
        return "\n".join([*cabecera, *cuerpo[:n], *([t("Y {resto} más.", resto=resto)] if resto > 0 else []), *pie])

    nombradas = len(cuerpo)
    while nombradas > 1 and len(mensaje(nombradas)) > MAX_CARACTERES:
        nombradas -= 1
    destinos, enviados = send_outside(conn, set(EVENTOS_DEL_RESUMEN), mensaje(nombradas)[:MAX_CARACTERES])
    if not destinos:
        return "completed", t("Ningún canal tiene marcado un aviso de peticiones: no se ha enviado")
    if not enviados:
        apuntar(conn, ids)
        return "failed", t("Discord y Telegram no aceptaron el resumen: se reintentará en el siguiente")
    return "completed", t("Resumen enviado con {n} peticiones", n=len(orden))


__all__ = ["EVENTOS_DEL_RESUMEN", "PENDIENTES_KEY", "apuntar", "enviar_resumen", "resumen_activo", "sin_menciones",
           "titulo_corto"]

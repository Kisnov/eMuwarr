"""Las estadísticas que el tracker de una subida da del torrent que subiste: seeders, leechers y veces completado.

La subida guarda la ficha del torrent (`upload_jobs.result_tracker`, la línea `Torrent URL:` de Uploadrr); de ella
sale solo el id numérico (`/torrents/<id>`) y se pide `GET /api/torrents/<id>` al tracker de la subida, con su clave y su
URL (`Tracker.url`), nunca a la URL que traiga la subida. Una llamada por subida y no por la lista:
la clave de eMuwarez la comparten Sonarr, Radarr, qui y las subidas con 30 peticiones por minuto, así que solo se pide al
abrir el detalle, con una caché corta en memoria.
La respuesta nunca lleva la URL ni la clave. Solo lectura.
"""
from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional

from ..integrations.base import IntegrationError, texto_de_error
from ..i18n import N_, t
from ..integrations.emu import emu_get_torrent
from . import my_torrents, upload_followup
from .settings import ajuste_de_tracker
from .trackers import obtener, pause_reason

logger = logging.getLogger(__name__)

TTL_CACHE = 300.0       # segundos que vale una lectura buena
TTL_FALLO = 30.0        # y una fallida
REFRESCO_MINIMO = 30.0  # «Actualizar» doesn't ask again sooner than this
_FICHA = re.compile(r"/torrents/(\d+)(?:[/?#]|$)")
MENSAJE_SIN_APROBAR = N_("{nombre} aún no enseña este torrent: estará pendiente de moderación (o lo han retirado). "
                         "Las cifras salen cuando lo aprueben.")
MENSAJES_SEGUIMIENTO = {
    upload_followup.GONE: N_("{nombre} ya no enseña este torrent, que antes salía: lo habrán retirado o sustituido. Mira "
                             "tus mensajes allí."),
    upload_followup.NEVER_LISTED: N_("{nombre} no enseña este torrent más de {days} días después de subirlo: puede "
                                     "seguir pendiente de moderación o haber sido rechazado. Mira tus mensajes allí."),
}

_lock = threading.Lock()
_cache: dict[tuple[str, str, int], tuple[float, dict[str, Any]]] = {}
# One read at a time per torrent: two «Actualizar» at once make one call, and an older answer never overwrites a newer.
_leyendo: dict[tuple[str, str, int], threading.Lock] = {}


def id_de_la_ficha(url: Optional[str]) -> Optional[int]:
    """El id del torrent en una URL de ficha (`https://…/torrents/123`), o None."""
    encontrada = _FICHA.search(url or "")
    return int(encontrada.group(1)) if encontrada else None


def _entero(valor: Any) -> Optional[int]:
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def _resumir(atributos: dict[str, Any]) -> dict[str, Any]:
    return {
        "seeders": _entero(atributos.get("seeders")),
        "leechers": _entero(atributos.get("leechers")),
        "completadas": _entero(atributos.get("times_completed")),
        "freeleech": str(atributos["freeleech"]) if atributos.get("freeleech") not in (None, "", "0%") else None,
        "doble_subida": bool(atributos.get("double_upload")),
    }


def estadisticas_de_la_subida(conn: sqlite3.Connection, job_id: int, *, refrescar: bool = False) -> dict[str, Any]:
    """`{aplica, configurado, disponible, mensaje, actualizado, seeders, leechers, completadas, ...}`.
    `aplica` es falso si la subida no existe o no llegó a su tracker (sin ficha). Un fallo del tracker es
    `disponible: false` con su mensaje, nunca una excepción."""
    fila = conn.execute("SELECT status, result_tracker, tracker FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
    torrent_id = id_de_la_ficha(fila["result_tracker"]) if fila and fila["status"] == "completed" else None
    base = {"aplica": torrent_id is not None, "configurado": False, "disponible": False, "mensaje": None,
            "actualizado": None}
    if torrent_id is None:
        return base
    tracker = obtener(fila["tracker"])
    clave = (ajuste_de_tracker(conn, "api_key", tracker.id) or "").strip()
    if not clave:
        return {**base, "mensaje": pause_reason(conn, tracker)
                or t("Falta la API key de {nombre} en Configuración.", nombre=tracker.nombre)}
    base["configurado"] = True
    huella = hashlib.sha256(clave.encode()).hexdigest()
    llave = (tracker.id, huella, torrent_id)  # la misma clave puede valer en dos trackers
    with _lock:
        leyendo = _leyendo.setdefault(llave, threading.Lock())
    with leyendo:
        resultado = _leer(llave, clave, torrent_id, tracker, refrescar)
    if resultado.get("pendiente_moderacion"):
        # A 404 alone reads as pending; your uploads' readings may know it was listed before, or has waited days.
        reading = my_torrents.reading_for_moderation(conn).get(tracker.id)
        mark = upload_followup.marks(conn).get(tracker.id, {}).get(torrent_id)
        if mark in (upload_followup.ABSENT, upload_followup.OUT_OF_LIST) or (reading and torrent_id in reading[1]):
            mark = upload_followup.GONE  # it was there and its page isn't now
        if mark in MENSAJES_SEGUIMIENTO:
            return {**base, "actualizado": resultado.get("actualizado"),
                    "mensaje": t(MENSAJES_SEGUIMIENTO[mark], nombre=tracker.nombre,
                                 days=upload_followup.DAYS_WITHOUT_LISTING)}
    return {**base, **_con_mensaje(resultado, tracker.nombre)}


def _leer(llave: tuple[str, str, int], clave: str, torrent_id: int, tracker: Any, refrescar: bool) -> dict[str, Any]:
    """The cached stats if still valid, or a fresh read stored in the cache. Called holding this torrent's lock."""
    ahora = time.monotonic()
    with _lock:
        guardado = _cache.get(llave)
        vigencia = REFRESCO_MINIMO if refrescar else (TTL_CACHE if guardado and guardado[1].get("disponible") else TTL_FALLO)
        if guardado and ahora - guardado[0] < vigencia:
            return guardado[1]
    try:
        atributos = emu_get_torrent(clave, torrent_id, tracker.url, tracker=tracker.uploadrr, nombre=tracker.nombre)
        resultado = {"disponible": True, "actualizado": datetime.now(timezone.utc).isoformat(), **_resumir(atributos)}
    except IntegrationError as exc:
        if exc.status == 404:
            # Lo normal: aún no la ha aprobado un moderador, y hasta entonces el tracker no la enseña.
            resultado = {"disponible": False, "pendiente_moderacion": True}
        else:
            logger.warning("No se pudieron leer las estadísticas del torrent %s en %s: %s", torrent_id, tracker.nombre,
                           texto_de_error(exc))
            resultado = {"disponible": False, "mensaje": texto_de_error(exc)}
    with _lock:
        _cache[llave] = (time.monotonic(), resultado)
    return resultado


def _con_mensaje(resultado: dict[str, Any], nombre: str) -> dict[str, Any]:
    # Translated on read: a cached entry outlives a language switch.
    if resultado.get("pendiente_moderacion"):
        return {**resultado, "mensaje": t(MENSAJE_SIN_APROBAR, nombre=nombre)}
    return resultado


def olvidar_cache() -> None:
    with _lock:
        _cache.clear()
        _leyendo.clear()

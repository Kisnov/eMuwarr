"""Avisos de tu cuenta de eMuwarez: lo que cambia entre una lectura del perfil y la siguiente (cada hora, con la tarea
«Leer tu cuenta»).

Sin llamadas nuevas: compara el perfil recién leído con el anterior. Cada aviso salta una vez, cuando cambia algo, y no
en cada lectura mientras sigue igual. Van a la campana y, si se activan en Ajustes → Notificaciones, a Discord/Telegram.
"""
from __future__ import annotations

import logging
import sqlite3
from typing import Any, Optional

from ..i18n import t
from .notification_center import emit
from .profile_history import bytes_from_text

logger = logging.getLogger(__name__)

EVENT_HR = "cuenta_hr_nuevo"
EVENT_GROUP = "cuenta_grupo_cambia"
EVENT_BUFFER = "cuenta_buffer_negativo"
EVENT_SEEDING = "cuenta_seeding_baja"
# Un bajón de seeding entre dos lecturas avisa si es de al menos esta parte de lo que sembrabas y este número de
# torrents: con 10 sembrando, perder 2 es normal; con 800, perder 200 es que qBittorrent se ha parado.
SEEDING_DROP = 0.2
MIN_SEEDING_DROP = 10


def _int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def notify_changes(conn: sqlite3.Connection, before: Optional[dict[str, Any]], now: dict[str, Any]) -> None:
    """Compara dos lecturas del perfil (CAMPOS de emu_profile) y avisa de lo que ha cambiado a peor o de grupo.
    Sin lectura anterior, o si es de otra cuenta, no hay con qué comparar. Nunca lanza: un aviso no puede romper la
    lectura del perfil."""
    if not before or before.get("username") != now.get("username"):
        return
    try:
        hr_before, hr_now = _int(before.get("hit_and_runs")), _int(now.get("hit_and_runs"))
        if hr_before is not None and hr_now is not None and hr_now > hr_before:
            new_values = hr_now - hr_before
            emit(conn, EVENT_HR,
                 t("Tienes un H&R nuevo en eMuwarez") if new_values == 1
                 else t("Tienes {n} H&R nuevos en eMuwarez", n=new_values),
                 t("Ahora tienes {n}. Mira en eMuwarez de qué torrent es y siémbralo hasta cumplir el tiempo mínimo.",
                   n=hr_now), level="warning")

        group_before, group_now = before.get("group"), now.get("group")
        if group_before and group_now and group_before != group_now:
            emit(conn, EVENT_GROUP, t("Tu grupo en eMuwarez ha cambiado"),
                 t("De {antes} a {ahora}.", antes=group_before, ahora=group_now))

        # El buffer de UNIT3D es lo que puedes bajar sin quedar por debajo del ratio mínimo del tracker.
        buffer_before, buffer_now = bytes_from_text(before.get("buffer")), bytes_from_text(now.get("buffer"))
        if buffer_before is not None and buffer_now is not None and buffer_before >= 0 > buffer_now:
            emit(conn, EVENT_BUFFER, t("Tu buffer en eMuwarez es negativo"),
                 t("Estás por debajo del ratio mínimo del tracker ({buffer}). Sube o siembra antes de bajar nada más.",
                   buffer=now.get("buffer")), level="error")

        seeding_before, seeding_now = _int(before.get("seeding")), _int(now.get("seeding"))
        if seeding_before is not None and seeding_now is not None:
            drop = seeding_before - seeding_now
            if drop >= max(MIN_SEEDING_DROP, seeding_before * SEEDING_DROP):
                emit(conn, EVENT_SEEDING, t("Siembras menos torrents en eMuwarez"),
                     t("{ahora} ahora, {antes} en la lectura anterior. ¿Se ha parado qBittorrent o ha perdido "
                       "torrents?", ahora=seeding_now, antes=seeding_before), level="warning")
    except Exception:
        logger.warning("No se pudieron comprobar los avisos de la cuenta", exc_info=True)

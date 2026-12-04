"""Tus objetivos en eMuwarez (subido, ratio, bonus, seeding o antigüedad) y tu fecha de alta, para Estadísticas.

La API de UNIT3D no da la fecha de alta, así que la escribes tú; los objetivos también. Se guardan tal cual en el estado
de la aplicación: el progreso y cuándo llegarás los calcula la interfaz con la última instantánea y los ritmos de la
semana. Unidades del `valor`: subido en TB, antigüedad en meses, el resto en su cifra.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from ..database import get_json_state, set_json_state

STATE_KEY = "estadisticas.objetivos"


def read(conn: sqlite3.Connection) -> dict[str, Any]:
    saved = get_json_state(conn, STATE_KEY) or {}
    return {"fecha_alta": saved.get("fecha_alta"), "objetivos": saved.get("objetivos") or []}


def save(conn: sqlite3.Connection, join_date: str | None, goals: list[dict[str, Any]]) -> dict[str, Any]:
    """Guarda y devuelve lo que se ha escrito (no lo vuelve a leer: otra petición podría haber escrito entre medias)."""
    data = {"fecha_alta": join_date, "objetivos": goals}
    set_json_state(conn, STATE_KEY, data)
    conn.commit()
    return data

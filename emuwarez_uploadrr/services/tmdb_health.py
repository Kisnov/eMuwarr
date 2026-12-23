"""Si TMDb responde, para «Necesita atención» del Panel.

Uploadrr necesita TMDb para subir: con la clave caducada el Panel decía «Todo en orden» y la subida fallaba
después. Se prueba como mucho una vez por hora, como el perfil de eMuwarez (services/emu_profile.py), y al cambiar la
clave en la siguiente carga del Panel.
"""
from __future__ import annotations

import hashlib
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

from ..database import get_json_state, get_setting_canonical, set_json_state
from ..i18n import language
from .integration_tests import test_tmdb_connection

STATE_KEY = "tmdb.salud"
TTL = timedelta(hours=1)

# Con el Panel abierto en varias pestañas, solo una prueba TMDb: las demás esperan como mucho ESPERA_A_OTRA y se llevan
# lo que guarde (o lo último guardado). The lock only guards the decision and `_EN_CURSO`, never the network call: a
# probe stuck on DNS must not hold every Panel request behind it.
_PROBING = threading.Lock()
_EN_CURSO: list[threading.Event] = []  # the probe in flight, if any
ESPERA_A_OTRA = 5  # seconds


def tmdb_error(conn: sqlite3.Connection, *, esperar: bool = True) -> str | None:
    """El fallo de la última prueba de TMDb, o None si respondió o aún no se sabe. `esperar=False`: if another probe
    is in flight, answers without waiting for it."""
    # The saved message is in the language it was probed in, so a language change probes again.
    key = (get_setting_canonical(conn, "tmdb.api_key") or "").strip()
    fingerprint = hashlib.sha256(f"{language()}:{key}".encode()).hexdigest()
    mia = otra = None
    with _PROBING:
        saved = get_json_state(conn, STATE_KEY) or {}
        if saved.get("huella") != fingerprint or _expired(saved):
            if _EN_CURSO:
                otra = _EN_CURSO[0]
            else:
                mia = threading.Event()
                _EN_CURSO.append(mia)
    if otra is not None:
        acabada = otra.wait(ESPERA_A_OTRA if esperar else 0)
        saved = get_json_state(conn, STATE_KEY) or {}
        if saved.get("huella") == fingerprint:
            return saved.get("error")
        # That one was for another key or language: this one's turn, once.
        return tmdb_error(conn, esperar=False) if acabada and esperar else None
    if mia is not None:
        try:
            r = test_tmdb_connection(conn=conn)
            saved = {"huella": fingerprint, "probado_at": datetime.now(timezone.utc).isoformat(),
                     "error": None if r["ok"] else r["message"]}
            set_json_state(conn, STATE_KEY, saved)
            conn.commit()
        finally:
            with _PROBING:
                _EN_CURSO.remove(mia)
            mia.set()
    return saved["error"]


def _expired(saved: dict) -> bool:
    try:
        return datetime.now(timezone.utc) - datetime.fromisoformat(saved["probado_at"]) >= TTL
    except (KeyError, TypeError, ValueError):
        return True
